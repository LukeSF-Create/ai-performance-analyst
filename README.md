# AI Performance Analyst

Local, read-only paid-media campaign analysis. Compare weighted CTR, CPC, CVR, CPA and spend, review data quality, and examine historical trends. Choose growth, balanced or cost-control priorities. No API key, external dependencies, account access or automatic budget changes.

## Two ways to use it

### Agent edition (standalone Python)
Clone this repository or download its ZIP. In the repository root:

```sh
python3 scripts/analyze.py examples/synthetic.csv --out demo-output --currency USD --target-cpa 40 --demo
python3 -m unittest discover -s tests -v
```

Open the generated HTML report and inspect metrics.json. For real data, replace the example with your authorized canonical CSV, remove --demo, specify the actual currency and omit unknown goals. Read the [schema](references/schema.md) and [fixed-window guide](references/fixed-window-cli.md). Historical analysis: `python3 scripts/history.py --help`.

### Skill edition (AI coding assistants)
The self-contained package is in [skills/ai-performance-analyst](skills/ai-performance-analyst). It includes the workflow, scripts, guides and fictional examples.

For Codex, download this repo, then copy the whole `skills/ai-performance-analyst` directory into your user skill directory (commonly `~/.codex/skills/`; use your configured skills directory if different). Restart or refresh the assistant and invoke the skill by name. Example prompt:

> Use ai-performance-analyst to compare the latest seven complete days against the preceding seven, identify drivers of CPA changes and recommend actions prioritizing cost control. Use the provided CSV and ask for missing context.

Generic installer (requires Node.js/npm and compatible host; not yet verified in this environment):

```sh
npx -y skills add LukeSF-Create/ai-performance-analyst --skill ai-performance-analyst
```

Python 3.9+ is required for both editions. The Skill uses the same transparent local engine as the standalone edition, not a separately trained model. All included examples are fictional. Keep actual input and outputs local, never submit private data to GitHub issues. Results are recommendations requiring human review, not forecasts or causal claims.

## 中文快速说明
Agent 版：下载代码后用 Python 运行示例，输出 HTML 和 JSON。Skill 版：将完整 Skill 文件夹安装到支持 Skills 的 AI 助手，再上传授权的汇总 CSV，用自然语言指定比较周期和运营模式，助手调用本地脚本并解释报告。未知目标与归因口径应明确标注，不应自行猜测。
