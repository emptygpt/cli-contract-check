"""Contract behavior tests, including command-line I/O and inert untrusted strings."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import cli_contract_check as checker

ROOT = Path(__file__).resolve().parent


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.contract = json.loads((ROOT / 'examples/contract.json').read_text())
        self.success = json.loads((ROOT / 'examples/pass-success.json').read_text())
        self.failure = json.loads((ROOT / 'examples/pass-failure.json').read_text())

    def kinds(self, capture, contract=None):
        return [v['kind'] for v in checker.check(capture, contract or self.contract)['violations']]

    def test_success_and_valid_application_failure_both_pass(self):
        for capture in (self.success, self.failure):
            with self.subTest(returncode=capture['returncode']):
                self.assertEqual(checker.check(capture, self.contract)['exit_code'], 0)

    def test_same_failure_with_alternate_code_is_rejected(self):
        self.failure['stderr'] = self.failure['stderr'].replace('INVALID_ARGUMENT', 'VALIDATION_ERROR')
        self.assertEqual(self.kinds(self.failure), ['ERROR_CODE_UNKNOWN'])

    def test_known_code_with_wrong_exit_is_rejected(self):
        self.failure['returncode'] = 3
        self.assertEqual(self.kinds(self.failure), ['RETURN_CODE_MISMATCH'])

    def test_non_json_prefixed_logs_trailing_logs_and_multiple_values(self):
        for text in ('not JSON', 'log\n{}', '{}\nlog', '{}\n{}', ''):
            with self.subTest(text=text):
                self.success['stdout'] = text
                self.assertEqual(self.kinds(self.success), ['JSON_INVALID'])

    def test_log_mixed_into_error_json_is_rejected(self):
        self.failure['stderr'] = 'DEBUG\n' + self.failure['stderr']
        self.assertEqual(self.kinds(self.failure), ['JSON_INVALID'])

    def test_stdout_on_failure_and_stderr_on_success_are_rejected(self):
        self.failure['stdout'] = 'log\n'
        self.success['stderr'] = 'warning\n'
        self.assertEqual(self.kinds(self.failure), ['STREAM_NOT_EMPTY'])
        self.assertEqual(self.kinds(self.success), ['STREAM_NOT_EMPTY'])

    def test_required_nested_field_missing(self):
        self.failure['stderr'] = '{"error":{"code":"INVALID_ARGUMENT"}}'
        self.assertEqual(self.kinds(self.failure), ['REQUIRED_FIELD_MISSING'])

    def test_missing_code_is_reported_once(self):
        self.failure['stderr'] = '{"error":{"message":"bad input"}}'
        self.assertEqual(self.kinds(self.failure), ['REQUIRED_FIELD_MISSING'])

    def test_missing_code_without_required_entry(self):
        self.contract['failure']['required'] = []
        self.failure['stderr'] = '{}'
        self.assertEqual(self.kinds(self.failure), ['ERROR_CODE_MISSING'])

    def test_null_satisfies_presence_but_not_error_code_type(self):
        self.success['stdout'] = '{"ok":null,"data":null}'
        self.assertEqual(self.kinds(self.success), [])
        for code in (None, 2, True, {}, []):
            self.failure['stderr'] = json.dumps({'error': {'code': code, 'message': 'bad'}})
            self.assertEqual(self.kinds(self.failure), ['ERROR_CODE_TYPE'])

    def test_json_pointer_escaping_arrays_and_root(self):
        self.contract['success']['required'] = ['', '/a~1b/~0key/0', '/']
        self.success['stdout'] = '{"a/b":{"~key":[null]},"":1}'
        self.assertEqual(self.kinds(self.success), [])
        for pointer in ('/a~1b/~0key/01', '/a~1b/~0key/-', '/a~1b/~0key/8', '/a~1b/~0key/' + '9'*5000):
            self.contract['success']['required'] = [pointer]
            self.assertEqual(self.kinds(self.success), ['REQUIRED_FIELD_MISSING'])

    def test_failure_json_on_stdout_and_required_stderr(self):
        self.contract['failure']['json_stream'] = 'stdout'
        self.contract['failure']['other_stream'] = 'nonempty'
        self.failure['stdout'] = self.failure['stderr']
        self.failure['stderr'] = ''
        self.assertEqual(self.kinds(self.failure), ['STREAM_EMPTY'])
        self.failure['stderr'] = 'human explanation'
        self.assertEqual(self.kinds(self.failure), [])

    def test_allow_other_stream_and_literal_whitespace(self):
        self.success['stderr'] = '\n'
        self.assertEqual(self.kinds(self.success), ['STREAM_NOT_EMPTY'])
        self.contract['success']['other_stream'] = 'allow'
        self.assertEqual(self.kinds(self.success), [])

    def test_duplicate_keys_and_nonfinite_numbers_rejected(self):
        for text in ('{"x":1,"x":2}', '{"x":NaN}', '{"x":Infinity}', '{"x":1e999}'):
            with self.subTest(text=text):
                self.success['stdout'] = text
                self.assertEqual(self.kinds(self.success), ['JSON_INVALID'])

    def test_invalid_capture_schema_including_command(self):
        for capture in ([], {'stdout':'', 'stderr':'', 'returncode':True},
                        {'stdout':{}, 'stderr':'', 'returncode':0},
                        {**self.success, 'command':'touch should-never-run'}):
            with self.assertRaises(checker.InputError):
                checker.check(capture, self.contract)

    def test_invalid_contract_not_silently_ignored(self):
        mutations = [
            lambda c: c.update(version=True),
            lambda c: c.update(unknown_option=True),
            lambda c: c['success'].update(returncodes=[True]),
            lambda c: c['failure'].update(json_stream='both'),
            lambda c: c['failure'].update(other_stream='ignore'),
            lambda c: c['failure'].update(code_pointer='/error/~2code'),
            lambda c: c['success'].update(required=['/ok','/ok']),
            lambda c: c['failure'].update(code_exit_map={'ERR':[0]}),
            lambda c: c['failure'].update(code_exit_map={'ERR':[]}),
            lambda c: c['failure'].update(code_exit_map={}),
        ]
        for mutate in mutations:
            contract = copy.deepcopy(self.contract)
            mutate(contract)
            with self.subTest(contract=contract), self.assertRaises(checker.InputError):
                checker.check(self.success, contract)

    def test_signal_returncode_can_be_mapped_explicitly(self):
        self.contract['failure']['code_exit_map']['INVALID_ARGUMENT'] = [-15]
        self.failure['returncode'] = -15
        self.assertEqual(self.kinds(self.failure), [])


class CLIIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='.test-', dir=ROOT)
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.capture = self.directory / 'capture.json'
        self.capture.write_text((ROOT / 'examples/pass-success.json').read_text())
        self.contract = ROOT / 'examples/contract.json'

    def run_cli(self, arguments=None, expected=0):
        if arguments is None:
            arguments = ['--capture', str(self.capture), '--contract', str(self.contract)]
        proc = subprocess.run([sys.executable, '-B', str(ROOT/'cli_contract_check.py'), *arguments],
                              capture_output=True, text=True, timeout=10, check=False)
        self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
        self.assertEqual(proc.stderr, '')
        self.assertEqual(len(proc.stdout.splitlines()), 1)
        output = json.loads(proc.stdout)
        self.assertEqual(output['exit_code'], expected)
        return output

    def test_three_exit_codes_and_single_json_stdout(self):
        for name, expected in [('pass-success.json',0), ('pass-failure.json',0),
                               ('fail-code.json',1), ('invalid-capture.json',2)]:
            with self.subTest(name=name):
                self.run_cli(['--capture', str(ROOT/'examples'/name), '--contract', str(self.contract)], expected)

    def test_argument_errors_are_json(self):
        for arguments in ([], ['--capture'], ['--unknown'], ['--capture','-', '--contract',str(self.contract)]):
            with self.subTest(arguments=arguments):
                self.run_cli(arguments, 2)

    def test_help_is_json(self):
        self.assertEqual(self.run_cli(['--help'])['status'], 'help')

    def test_malformed_outer_json_is_input_error(self):
        for text in ('{', '{"stdout":"","stdout":"","stderr":"","returncode":0}', '{"x":NaN}'):
            self.capture.write_text(text)
            self.assertEqual(self.run_cli(expected=2)['errors'][0]['source'], 'capture')

    def test_invalid_contract_is_input_error(self):
        self.contract = self.directory / 'contract.json'
        self.contract.write_text('{"version":1}')
        self.assertEqual(self.run_cli(expected=2)['errors'][0]['source'], 'contract')

    def test_non_utf8_and_oversized_and_deep_input(self):
        for raw in (b'\xff', b' ' * (checker.MAX_FILE_BYTES+1), b'['*2000 + b']'*2000):
            self.capture.write_bytes(raw)
            self.run_cli(expected=2)

    def test_missing_file_and_directory_are_input_error(self):
        self.capture = self.directory / 'missing.json'
        self.run_cli(expected=2)
        self.capture = self.directory
        self.run_cli(expected=2)

    def test_symlink_rejected(self):
        link = self.directory / 'link.json'
        link.symlink_to(self.capture)
        self.capture = link
        self.run_cli(expected=2)

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'FIFO requires POSIX')
    def test_fifo_rejected_without_blocking(self):
        self.capture = self.directory / 'fifo'
        os.mkfifo(self.capture)
        self.run_cli(expected=2)

    def test_shell_text_is_inert_even_inside_json(self):
        marker = self.directory / 'must-not-exist'
        payload = '$(touch ' + str(marker) + '); `touch ' + str(marker) + '`'
        self.capture.write_text(json.dumps({'stdout':json.dumps({'ok':True,'data':payload}), 'stderr':'','returncode':0}))
        self.run_cli()
        self.assertFalse(marker.exists())

    def test_unknown_command_field_rejected_and_not_executed(self):
        marker = self.directory / 'must-not-exist'
        self.capture.write_text(json.dumps({'stdout':'{}','stderr':'','returncode':0,'command':'touch '+str(marker)}))
        self.run_cli(expected=2)
        self.assertFalse(marker.exists())

    def test_capture_contents_do_not_resolve_includes_or_paths(self):
        self.capture.write_text(json.dumps({'stdout':json.dumps({'ok':True,'data':{'$ref':'/this/file/must/not/be/read'}}), 'stderr':'','returncode':0}))
        self.run_cli()


if __name__ == '__main__':
    unittest.main()
