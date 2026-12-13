/** 启动/运行日志一律走 stderr，绝不污染 stdout（stdio MCP 协议通道）。 */
export function log(...parts: unknown[]): void {
  const line = parts
    .map((p) => (typeof p === "string" ? p : JSON.stringify(p)))
    .join(" ");
  process.stderr.write(`[yuridb-mcp] ${line}\n`);
}
