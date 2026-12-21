# Aegis Trace Lab

Extract the archive first. Open **aegis-lab.html** in a modern browser. The interface is in Chinese. The sample data is synthetic. No account, model key or server required.

- **耗时增幅最大** jumps to the largest increase in call duration.
- **新增异常** shows new failures. **治理变化** shows permission changes.
- **打开 JSONL** opens one or two Aegis SDK files locally. For a single trace, **运行诊断** links to individual calls. **清除并返回示例** discards the session.
- **复制汇总 Markdown** copies aggregate metrics. Check them before sharing.

先解压，再用现代浏览器打开 **aegis-lab.html**。内含三条合成运行记录。先点「耗时增幅最大」，再点「治理变化」查看退款为什么被阻止。选择审批版可查看等待人工决定时的记录。

打开自己的数据时使用 Aegis SDK 输出的 UTF-8 JSONL。单文件最多 4 MiB，单条运行最多 500 个节点。浏览器在当前页处理文件。关闭或刷新会清除当前选择。只打开来源可信且获准查看的数据。

If local files are restricted, serve this extracted directory alone on loopback and open http://127.0.0.1:8787/aegis-lab.html. Keep private trace files outside the served directory.

```sh
python -m http.server 8787 --bind 127.0.0.1
```

## Optional CLI

Use Node 22.12+ (22.x) or 24+. Run from the extracted directory. No npm install needed.

```sh
node aegis-compare.mjs --help
node aegis-compare.mjs --inspect trace.jsonl
node aegis-compare.mjs base.jsonl candidate.jsonl --max-slowdown 25 --fail-on-policy-change
```

Exit code 0 means no selected check failed, 1 means a threshold fired and 2 means an invalid or unsuitable input. Keep NOTICES.txt with the CLI when distributing it.

[Full guide and examples](https://github.com/Szarx/aegis-runtime/blob/main/docs/trace-lab.md) · [Apache 2.0](https://github.com/Szarx/aegis-runtime/blob/main/LICENSE)
