// Small hand-rolled Python tokenizer for single lines. No dependency, no HTML output:
// callers render the tokens as text, so source code is never interpreted as markup.

export type TokenType = 'keyword' | 'string' | 'comment' | 'number' | 'plain'

export interface Token {
  text: string
  type: TokenType
}

const KEYWORDS = new Set([
  'False', 'None', 'True', 'and', 'as', 'assert', 'async', 'await', 'break', 'class', 'continue', 'def', 'del',
  'elif', 'else', 'except', 'finally', 'for', 'from', 'global', 'if', 'import', 'in', 'is', 'lambda', 'nonlocal',
  'not', 'or', 'pass', 'raise', 'return', 'try', 'while', 'with', 'yield', 'match', 'case',
])

export const TOKEN_COLORS: Record<TokenType, string> = {
  keyword: '#c4a1ff',
  string: '#86efac',
  comment: '#8b8aa0',
  number: '#fbbf24',
  plain: 'inherit',
}

const NUMBER = /^(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|(?:\d[\d_]*\.?[\d_]*|\.\d[\d_]*)(?:[eE][+-]?\d+)?[jJ]?)/
const IDENT = /^[A-Za-z_][A-Za-z0-9_]*/
const STRING_PREFIX = /^(?:[rRbBuUfF]{1,2})?(?:"""|'''|"|')/

/** Split one line of Python into tokens. Unterminated strings run to the end of the line. */
export function tokenizePython(line: string): Token[] {
  const tokens: Token[] = []
  let plain = ''
  const flush = () => {
    if (plain) tokens.push({ text: plain, type: 'plain' })
    plain = ''
  }
  let i = 0
  while (i < line.length) {
    const rest = line.slice(i)
    const ch = line[i]
    if (ch === '#') {
      flush()
      tokens.push({ text: rest, type: 'comment' })
      break
    }
    const prefix = STRING_PREFIX.exec(rest)
    if (prefix) {
      flush()
      const quote = prefix[0].replace(/^[A-Za-z]+/, '')
      let j = prefix[0].length
      let closed = false
      while (j < rest.length) {
        if (rest[j] === '\\') { j += 2; continue }
        if (rest.startsWith(quote, j)) { j += quote.length; closed = true; break }
        j++
      }
      const end = closed ? j : rest.length
      tokens.push({ text: rest.slice(0, Math.min(end, rest.length)), type: 'string' })
      i += Math.min(end, rest.length)
      continue
    }
    const ident = IDENT.exec(rest)
    if (ident) {
      if (KEYWORDS.has(ident[0])) { flush(); tokens.push({ text: ident[0], type: 'keyword' }) }
      else plain += ident[0]
      i += ident[0].length
      continue
    }
    const num = /[0-9.]/.test(ch) ? NUMBER.exec(rest) : null
    if (num && num[0] !== '.' && num[0] !== '') {
      flush()
      tokens.push({ text: num[0], type: 'number' })
      i += num[0].length
      continue
    }
    plain += ch
    i++
  }
  flush()
  return tokens
}
