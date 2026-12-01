# AI Performance Analyst

Local, read-only paid-media campaign analysis. Compare weighted CTR, CPC, CVR, CPA and spend, review data quality, and examine historical trends. Choose growth, balanced or cost-control priorities. No API key or external package dependency is required for local analysis. No ad-account access or automatic budget changes. Optional AI interpretation uses an API endpoint and token you supply only after an explicit preview and approval.

## Three ways to use it

### Agent edition (local graphical app)

Requires Python 3.9+. Download or clone the repository and start from its root:

```sh
python3 app.py
```

On Windows, run `py -3 app.py` or double-click `start-windows.bat`. On macOS, use the terminal command above or double-click `start-macos.command` if your OS permits the launcher. It opens the browser at `http://127.0.0.1:8765/`; keep the terminal running, and press Ctrl+C to stop. If the port is occupied, use `python3 app.py --port 8766`. Use `--no-browser` if you prefer opening the local URL yourself.

1. Select Quick audit (up to 30 days) or Historical review (up to 3 years), enter the relevant settings and select an authorized UTF-8 canonical CSV. Choose **Load fictional demo** for a no-data walkthrough. Historical review accepts an optional operation log; without verified available_at snapshots it remains retrospective and does not score future decisions.
2. Run locally, review the weighted metrics and observations, and download the anonymous HTML/JSON report. Quick audit also offers Markdown. The GUI caps each CSV at 5 MiB (up to 90,000 input rows; 1,000 campaigns; 200,000 history campaign-day span). Use direct CLI for larger files. Input is aggregate, never customer-level data or credentials.
3. Optional AI review: enter your chosen provider protocol, full HTTPS API endpoint and model identifier. Preview the exact request (minimized aggregate data and instruction only), then explicitly approve a single send with your own token. No API call occurs automatically. It supports OpenAI-compatible Chat Completions and Anthropic Messages protocols, not all proprietary API shapes. The app does not create or bill a provider account. Monitor your provider costs, terms and retention.

See [local app privacy and security](references/local-app-privacy.md) for what stays local, what leaves the device and limits. Use only data you are authorized to process and share.

### Direct CLI (standalone Python)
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

The optional third-party Skills CLI collects anonymous installation telemetry; to opt out on macOS/Linux, prefix the install command with `DISABLE_TELEMETRY=1`. See the [installer's telemetry documentation](https://github.com/vercel-labs/skills/blob/main/docs/troubleshooting.md#telemetry). Manual installation does not require the installer.

Python 3.9+ is required for both editions. The Skill uses the same transparent local engine as the standalone edition, not a separately trained model. All included examples are fictional. Keep actual input and outputs local, never submit private data to GitHub issues. Results are recommendations requiring human review, not forecasts or causal claims.

## Beta testing and feedback

Try the fictional demo in any edition and share setup friction, missing metrics, or suggestions via the [beta feedback template](https://github.com/LukeSF-Create/ai-performance-analyst/issues/new?template=beta-feedback.md). GitHub issues are public: please never include private CSVs, credentials, confidential screenshots or customer identities.

## 中文快速说明
Agent 图形版：下载代码后运行 `python3 app.py`，浏览器即会打开本地工作台，可以上传聚合 CSV、查看报告或选择虚构演示。默认不联网。可选 AI 解读需要用户自带 API Token，先确认准确的聚合摘要及目标 HTTPS API，再授权发送一次；服务商有可能收费及保留请求数据。CLI 版仍可直接运行示例脚本，输出 HTML 和 JSON。Skill 版：将完整 Skill 文件夹安装到支持 Skills 的 AI 助手，再上传授权的汇总 CSV，用自然语言指定比较周期和运营模式，助手调用本地脚本并解释报告。未知目标与归因口径应明确标注，不应自行猜测。
