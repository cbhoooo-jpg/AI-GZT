/**
 * 气泡文本渲染规范化（纯展示层工具）
 * 目标:收敛气泡开头、工具调用起始标记之前的连续空行，避免 white-space: pre-wrap 下出现整行空白。
 * 边界:只做展示层字符串变换 —— 不改数据、不回写落盘、不影响模型上下文；
 *      正文段落之间的空行原样保留（不做全局删空行）。
 */

/** 平台工具调用起始标记（拆分拼接，避免源码里出现完整字面量） */
const TK_OPEN = '【' + '工具调用' + '开始' + '】'

/** 气泡开头的连续空行（允许每行前后有空格 / 全角空格） */
const RE_LEADING_BLANKS = /^(?:[ \t\u3000]*\r?\n)+/

/** 工具起始标记之前的连续空行（标记本行可带缩进，避免误伤行内引用该标记的句子） */
const RE_BLANKS_BEFORE_TK = new RegExp(
  '(?:\\r?\\n[ \\t\\u3000]*){2,}(?=[ \\t\\u3000]*' + TK_OPEN + ')',
  'g'
)

/**
 * 规范化一条气泡文本用于渲染。
 * @param input 原始消息内容（非字符串按空串处理）
 * @returns 规范化后的展示文本（空串仍返回空串）
 */
export function normalizeBubbleText(input: unknown): string {
  const src = input == null ? '' : String(input)
  if (!src) return src
  // ① 气泡开头:去掉所有前导空行（首行仅含空白的换行一并去掉）
  let out = src.replace(RE_LEADING_BLANKS, '')
  // ② 工具调用起始标记之前:连续空行收敛为 1 个换行（标记仍独占一行）
  if (out.indexOf(TK_OPEN) >= 0) out = out.replace(RE_BLANKS_BEFORE_TK, '\n')
  return out
}