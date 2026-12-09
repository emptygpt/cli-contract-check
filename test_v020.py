"""Regression coverage for explicit line selection and command capture."""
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


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.contract = json.loads((ROOT/'examples/contract.json').read_text())
        self.capture = json.loads((ROOT/'examples/pass-failure.json').read_text())
        self.contract['failure']['json_select'] = 'last_line'

    def test_mixed_stderr_original_regression(self):
        self.capture['stderr'] = 'log line\n' + self.capture['stderr'] + '\n'
        self.assertEqual(checker.check(self.capture,self.contract)['status'],'pass')

    def test_default_remains_strict(self):
        self.capture['stderr'] = 'log line\n' + self.capture['stderr']
        del self.contract['failure']['json_select']
        self.assertEqual(checker.check(self.capture,self.contract)['violations'][0]['kind'],'JSON_INVALID')

    def test_blank_lines_crlf_and_empty(self):
        self.capture['stderr'] = 'log\r\n'+self.capture['stderr']+'\r\n  \r\n'
        self.assertEqual(checker.check(self.capture,self.contract)['status'],'pass')
        self.capture['stderr']='\n  \n'
        self.assertEqual(checker.check(self.capture,self.contract)['violations'][0]['kind'],'JSON_INVALID')

    def test_trailing_log_is_not_skipped(self):
        self.capture['stderr'] += '\ntrailing log'
        self.assertEqual(checker.check(self.capture,self.contract)['violations'][0]['kind'],'JSON_INVALID')

    def test_selected_line_still_rejects_duplicate_keys(self):
        self.capture['stderr']='log\n{"error":{},"error":{}}'
        self.assertEqual(checker.check(self.capture,self.contract)['violations'][0]['kind'],'JSON_INVALID')

    def test_success_selection(self):
        self.contract['success']['json_select']='last_line'
        capture={'stdout':'log\n{"ok":true,"data":null}\n','stderr':'','returncode':0}
        self.assertEqual(checker.check(capture,self.contract)['status'],'pass')

    def test_invalid_selection_rejected(self):
        for value in ('last',None,[],True):
            self.contract['failure']['json_select']=value
            with self.assertRaises(checker.InputError): checker.check(self.capture,self.contract)


class RunTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory=Path(self.temp.name)
        self.contract=ROOT/'examples/contract.json'

    def run_cli(self,args,expected=0):
        proc=subprocess.run([sys.executable,'-B',str(ROOT/'cli_contract_check.py'),*args],capture_output=True,text=True,timeout=10)
        self.assertEqual(proc.returncode,expected,proc.stdout+proc.stderr)
        self.assertEqual(proc.stderr,'')
        output=json.loads(proc.stdout)
        self.assertEqual(output['exit_code'],expected)
        return output

    def arguments(self,code):
        return ['--contract',str(self.contract),'--run','--',sys.executable,'-c',code]

    def test_capture_success(self):
        self.assertEqual(self.run_cli(self.arguments('print(\'{"ok":true,"data":null}\')'))['status'],'pass')

    def test_capture_failure_and_violation(self):
        code='import sys; print(\'{"error":{"code":"INVALID_ARGUMENT","message":"bad"}}\',file=sys.stderr); sys.exit(2)'
        self.assertEqual(self.run_cli(self.arguments(code))['capture_returncode'],2)
        self.run_cli(self.arguments('print("not JSON")'),1)

    def test_missing_executable(self):
        output=self.run_cli(['--contract',str(self.contract),'--run','--',str(self.directory/'absent')],2)
        self.assertEqual(output['errors'][0]['source'],'run')

    def test_timeout(self):
        self.run_cli(['--timeout','0.05',*self.arguments('import time; time.sleep(5)')],2)

    def test_output_limit(self):
        self.run_cli(self.arguments('print("x"*1100000)'),2)

    def test_no_shell_interpretation(self):
        marker=self.directory/'marker'
        payload='$(touch '+str(marker)+')'
        code='import json,sys; print(json.dumps({"ok":True,"data":sys.argv[1]}))'
        self.run_cli([*self.arguments(code),payload])
        self.assertFalse(marker.exists())

    def test_bad_contract_checked_before_execution(self):
        marker=self.directory/'marker'
        self.contract=self.directory/'bad.json'
        self.contract.write_text('{}')
        self.run_cli(self.arguments('from pathlib import Path; Path('+repr(str(marker))+').touch()'),2)
        self.assertFalse(marker.exists())

    def test_invalid_run_arguments(self):
        for args in (['--run'],['--run','--'],['--capture','x','--run','--','x'],['--timeout','NaN'],['--timeout','0']):
            self.run_cli(['--contract',str(self.contract),*args],2)
