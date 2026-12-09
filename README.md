# cli-contract-check

用一条命令校验一份已捕获的 CLI 输出。为某类失败指定唯一的错误码及允许的退出码，就能发现其他调用对同类失败返回了不同的错误码。适用于为 agent 工具及 MCP 命令行入口编写回归检查。

## 快速运行

在项目根目录运行。需要 Python 3.9 或更新版本，使用标准库。

```bash
python3 -B cli_contract_check.py --capture examples/fail-code.json --contract examples/contract.json
```

检查器退出 `1`，并在报告里返回 `ERROR_CODE_UNKNOWN`。在这组合成样例中，契约允许参数错误返回 `INVALID_ARGUMENT`，而样例返回了 `VALIDATION_ERROR`。同一契约下，[基准失败样例](examples/pass-failure.json) 通过检查。

## 真实 CLI 样例

两个样例来自 `xy-fleet task show` 的只读调用。成功样例保留响应外层结构，用示例 ID 替换实际 ID，省略任务详情。失败样例来自查询不存在的 `sample-missing`，保留 `no_task` 错误码及对应消息，省略提示字段。两份样例保留应用退出码与输出流，复跑只需要本仓库和 Python。

```bash
python3 -B cli_contract_check.py --capture examples/xy-fleet-success.json --contract examples/xy-fleet-contract.json
python3 -B cli_contract_check.py --capture examples/xy-fleet-failure.json --contract examples/xy-fleet-contract.json
```

两条命令都返回 `status: pass`，检查器退出 `0`。成功调用在 stdout 返回 JSON，应用退出 `0`。查无任务时也在 stdout 返回 JSON，应用退出 `1`，符合 `no_task → 1` 的约定。两次调用的 stderr 均为空。

## 输入与报告

捕获文件需要调用方保存两条流和应用退出码。`stdout`、`stderr` 是字符串，`returncode` 是整数。下面是一份合法的捕获文件。

```json
{
  "stdout": "",
  "stderr": "{\"error\":{\"code\":\"INVALID_ARGUMENT\",\"message\":\"bad input\"}}",
  "returncode": 2
}
```

从 [合成契约](examples/contract.json) 或 [真实样例契约](examples/xy-fleet-contract.json) 改起。`version` 为 `1`。`success.returncodes` 决定哪些应用退出码走成功规则，其余走失败规则。每条规则用 `json_stream` 指定承载 JSON 的流，用 `other_stream` 指定另一条流的约束（`empty`、`nonempty` 或 `allow`），用 `required` 列出必填的 JSON Pointer。失败规则另用 `code_pointer` 定位字符串错误码，以 `code_exit_map` 指定每个错误码允许的退出码。为同类错误指定一个代码，并逐一检查相关捕获文件。

检查器向 stdout 输出一行 JSON，`violations` 列出违规项。`--help` 同样返回 JSON。

| 检查器退出码 | 含义 |
| --- | --- |
| `0` | 契约满足，包括符合约定的应用失败。 |
| `1` | 发现契约违规，例如 JSON 无效、缺少字段、未知错误码或退出码不符。 |
| `2` | 参数、文件或输入结构无效。 |

检查器离线读取两个显式给出的 UTF-8 普通文件，每个文件最多 1 MiB。每条指定流须包含一个完整的 JSON 值。字段检查仅验证是否存在，业务语义和失败类别由调用方确定。工具把捕获的输出当作数据处理。

## 测试

```bash
python3 -B demo.py
python3 -B -m unittest -v
```

八组合成样例覆盖三种检查器退出码，单测也覆盖流内日志、错误码变化及输入校验。问题背景见 [MCP Inspector #3138](https://github.com/modelcontextprotocol/inspector/issues/3138)。

MIT 许可证见 [LICENSE](LICENSE)。
