// Playground artifact renderer. Runs inside a sandboxed iframe (null origin).
// The parent posts {type:'render', kind, content, title, dark}; this builds a
// whole document for the kind and writes it over this one. Script errors in
// the artifact are posted back as {type:'pg-error', message}.
;(function () {
  'use strict'
  var LIB = '/playground-libs/'
  var rendered = false

  function json(value) {
    // Safe to inline inside <script>: no "</script>" or "<!--" can survive.
    return JSON.stringify(value).replace(/</g, '\\u003c').replace(/\u2028/g, '\\u2028').replace(/\u2029/g, '\\u2029')
  }

  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
    })
  }

  var IMPORTMAP =
    '<script type="importmap">' +
    json({ imports: { three: LIB + 'three/three.module.min.js', 'three/addons/': LIB + 'three/addons/' } }) +
    '</script>'

  // First in every document: report script errors to the pane.
  var REPORTER =
    '<script>(function(){function send(m){try{parent.postMessage({type:"pg-error",message:String(m).slice(0,500)},"*")}catch(e){}}' +
    'addEventListener("error",function(e){send(e.message||"Script error")});' +
    'addEventListener("unhandledrejection",function(e){send((e.reason&&e.reason.message)||e.reason||"Unhandled rejection")})})()</script>'

  function base(dark) {
    var ink = dark ? '#e3e9ed' : '#242f3d'
    var soft = dark ? '#a7b2bc' : '#56606d'
    var bg = dark ? '#1a2128' : '#fafcfe'
    var rule = dark ? '#ffffff24' : '#242f3d24'
    var accent = dark ? '#71add0' : '#27709c'
    return (
      '<style>:root{color-scheme:' + (dark ? 'dark' : 'light') + ';--ink:' + ink + ';--soft:' + soft + ';--bg:' + bg +
      ';--rule:' + rule + ';--accent:' + accent + '}' +
      '*{box-sizing:border-box}html,body{margin:0;height:100%}' +
      'body{background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}' +
      'a{color:var(--accent)}' +
      '.pg-error{margin:16px;padding:12px 14px;border:1px solid var(--rule);border-radius:10px;font:13px/1.5 ui-monospace,monospace;white-space:pre-wrap;color:var(--soft)}' +
      '</style>'
    )
  }

  function doc(head, body, dark) {
    return (
      '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">' +
      REPORTER + base(dark) + head + '</head><body>' + body + '</body></html>'
    )
  }

  function htmlDoc(content, dark) {
    var src = String(content)
    var inject = REPORTER + (/type=["']importmap["']/i.test(src) ? '' : IMPORTMAP)
    // The import map must come before any module script, so it goes first in <head>.
    if (/<head[^>]*>/i.test(src)) return src.replace(/<head[^>]*>/i, function (m) { return m + inject })
    if (/<html[^>]*>/i.test(src)) return src.replace(/<html[^>]*>/i, function (m) { return m + '<head>' + inject + '</head>' })
    return doc(IMPORTMAP, src, dark)
  }

  function markdownDoc(content, dark) {
    var css =
      '<style>article{max-width:72ch;margin:0 auto;padding:20px 24px 40px}' +
      'h1,h2,h3{line-height:1.2;letter-spacing:-.01em}h1{font-size:1.6em}h2{font-size:1.3em;margin-top:1.6em}' +
      'table{border-collapse:collapse;display:block;overflow-x:auto}th,td{border-bottom:1px solid var(--rule);padding:6px 10px;text-align:left}' +
      'code{font:0.9em ui-monospace,monospace}pre{overflow-x:auto;padding:12px;border:1px solid var(--rule);border-radius:8px}' +
      'blockquote{margin:0;padding-left:14px;border-left:3px solid var(--rule);color:var(--soft)}img{max-width:100%}.mermaid{text-align:center}</style>'
    var script =
      '<script src="' + LIB + 'marked.min.js"></script><script src="' + LIB + 'mermaid.min.js"></script><script>' +
      'var SRC=' + json(String(content)) + ';' +
      'var el=document.getElementById("md");el.innerHTML=marked.parse(SRC,{gfm:true});' +
      'var blocks=el.querySelectorAll("code.language-mermaid");' +
      'if(blocks.length){mermaid.initialize({startOnLoad:false,securityLevel:"strict",theme:' + json(dark ? 'dark' : 'neutral') + '});' +
      'blocks.forEach(function(b){var d=document.createElement("div");d.className="mermaid";d.textContent=b.textContent;b.parentElement.replaceWith(d)});' +
      'mermaid.run({querySelector:".mermaid"}).catch(function(e){console.error(e)})}' +
      '</script>'
    return doc(css, '<article id="md"></article>' + script, dark)
  }

  function mermaidDoc(content, dark) {
    var css =
      '<style>#m{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;padding:16px}' +
      '#m svg{max-width:100%!important;max-height:100%;width:100%;height:100%}</style>'
    var script =
      '<script src="' + LIB + 'mermaid.min.js"></script><script>' +
      'mermaid.initialize({startOnLoad:false,securityLevel:"strict",theme:' + json(dark ? 'dark' : 'neutral') + '});' +
      'mermaid.render("pg-diagram",' + json(String(content)) + ').then(function(r){document.getElementById("m").innerHTML=r.svg})' +
      '.catch(function(e){var p=document.createElement("pre");p.className="pg-error";p.textContent="Mermaid could not draw this diagram:\\n"+(e&&e.message||e);' +
      'document.getElementById("m").replaceWith(p);parent.postMessage({type:"pg-error",message:String(e&&e.message||e).slice(0,500)},"*")})' +
      '</script>'
    return doc(css, '<div id="m"></div>' + script, dark)
  }

  function svgDoc(content, dark) {
    var css = '<style>body{display:flex;align-items:center;justify-content:center;padding:12px}svg{width:100%;height:100%;max-height:100%}</style>'
    return doc(css, String(content), dark)
  }

  function sheetDoc(content, title, dark) {
    var css =
      '<style>body{display:flex;flex-direction:column}' +
      '.bar{display:flex;justify-content:flex-end;padding:8px 10px;border-bottom:1px solid var(--rule)}' +
      '.bar button{font:inherit;font-size:13px;color:var(--ink);background:transparent;border:1px solid var(--rule);border-radius:99px;padding:4px 12px;cursor:pointer}' +
      '.wrap{flex:1;overflow:auto}table{border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums;min-width:100%}' +
      'td{border-bottom:1px solid var(--rule);padding:5px 10px;white-space:nowrap}' +
      'tr:first-child td{position:sticky;top:0;background:var(--bg);font-weight:600;color:var(--soft)}' +
      'td[data-t="n"]{text-align:right}</style>'
    var script =
      '<script src="' + LIB + 'xlsx.full.min.js"></script><script>' +
      'var wb=XLSX.read(' + json(String(content)) + ',{type:"string",raw:false});' +
      'var ws=wb.Sheets[wb.SheetNames[0]];' +
      'document.getElementById("t").innerHTML=XLSX.utils.sheet_to_html(ws,{header:"",footer:""});' +
      'document.getElementById("x").onclick=function(){XLSX.writeFile(wb,' + json((title || 'sheet').replace(/[\\/:*?"<>|]+/g, ' ').trim() + '.xlsx') + ')};' +
      '</script>'
    return doc(css, '<div class="bar"><button id="x" type="button">Download .xlsx</button></div><div class="wrap" id="t"></div>' + script, dark)
  }

  function build(d) {
    var dark = !!d.dark
    switch (d.kind) {
      case 'html': return htmlDoc(d.content, dark)
      case 'markdown': return markdownDoc(d.content, dark)
      case 'mermaid': return mermaidDoc(d.content, dark)
      case 'svg': return svgDoc(d.content, dark)
      case 'sheet': return sheetDoc(d.content, d.title, dark)
      default: return doc('', '<pre class="pg-error">Unknown artifact kind: ' + esc(d.kind) + '</pre>', dark)
    }
  }

  addEventListener('message', function (e) {
    if (rendered || e.source !== parent) return
    var d = e.data
    if (!d || d.type !== 'render' || typeof d.content !== 'string') return
    rendered = true
    var html = build(d)
    document.open()
    document.write(html)
    document.close()
  })
  parent.postMessage({ type: 'ready' }, '*')
})()
