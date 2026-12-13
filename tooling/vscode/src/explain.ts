import { Buffer } from "node:buffer";

interface Position {
  readonly line: number;
  readonly character: number;
}

export interface ExplainRequest {
  readonly args: readonly string[];
  readonly symbol: string;
  readonly line: number;
  readonly col: number;
}

export function explainRequest(
  fileName: string,
  lineText: string,
  cursor: Position,
  symbol: string,
): ExplainRequest {
  const { line, character } = cursor;
  if (!Number.isSafeInteger(line) || line < 0 || !Number.isSafeInteger(character) ||
      character < 0 || character > lineText.length) {
    throw new RangeError("Invalid explain position");
  }
  // VS Code counts UTF-16 units. Nebula's CLI indexes source bytes from 1.
  const previous = lineText.codePointAt(character - 1);
  if (previous !== undefined && previous > 0xffff) {
    throw new RangeError("The cursor splits a Unicode character");
  }
  const col = Buffer.byteLength(lineText.slice(0, character), "utf8") + 1;
  // Let the compiler discover the package and workspace for this specific file.
  const args = ["explain", fileName, "--file", fileName];
  if (symbol) args.push("--symbol", symbol);
  args.push("--line", String(line + 1), "--col", String(col), "--format", "json");
  return { args, symbol, line: line + 1, col };
}

type Row = Record<string, unknown>;

function isRow(value: unknown): value is Row {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function entries(report: Row, key: string): Row[] {
  const rows = report[key];
  if (!Array.isArray(rows) || !rows.every(isRow)) {
    throw new TypeError("Invalid explain section " + key);
  }
  return rows;
}

function text(row: Row, key: string): string {
  const value = row[key];
  if (typeof value !== "string") throw new TypeError("Invalid explain field " + key);
  return value;
}

function coordinate(row: Row, key: string): number {
  const value = row[key];
  if (typeof value !== "number" || !Number.isSafeInteger(value) || value <= 0) {
    throw new TypeError("Invalid explain coordinate " + key);
  }
  return value;
}

export function renderExplanation(output: string, request: ExplainRequest): string[] {
  const report: unknown = JSON.parse(output);
  if (!isRow(report) || report.schema_version !== 1) {
    throw new TypeError("Unsupported explain report version");
  }
  const query = report.query;
  if (!isRow(query) || query.line !== request.line || query.col !== request.col ||
      query.symbol !== request.symbol) {
    throw new TypeError("Explain report does not match the requested position");
  }

  const lines: string[] = [];
  for (const row of entries(report, "symbol_matches")) {
    const location = [text(row, "path"), coordinate(row, "line"), coordinate(row, "col")].join(":");
    lines.push("match " + text(row, "detail") + " @ " + location);
  }
  for (const row of entries(report, "variables")) {
    lines.push("var fn=" + text(row, "function") + " name=" + text(row, "name") +
               " rep=" + text(row, "rep") + " owner=" + text(row, "owner"));
  }
  for (const row of entries(report, "async")) {
    const carried = row.carried_values;
    if (!Array.isArray(carried) || !carried.every(item => typeof item === "string")) {
      throw new TypeError("Invalid carried_values in async explanation");
    }
    lines.push("async kind=" + text(row, "kind") + " fn=" + text(row, "function") +
               " allocation=" + text(row, "allocation") + " summary=" + text(row, "summary") +
               (carried.length === 0 ? "" : " carried=" + carried.join(",")));
  }
  for (const row of entries(report, "transport")) {
    lines.push("transport " + text(row, "surface") + " fn=" + text(row, "function") +
               " " + text(row, "summary"));
  }
  for (const row of entries(report, "diagnostics")) {
    lines.push("diag " + text(row, "code") + " " + text(row, "message"));
  }
  return lines;
}
