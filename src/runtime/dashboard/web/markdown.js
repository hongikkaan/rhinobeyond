"use strict";

// SQLite and status files are untrusted. Only build known DOM nodes, never insert HTML.
const dashboardMarkdown = new window.markdownit({ html: false, linkify: true });
dashboardMarkdown.linkify.set({ fuzzyLink: false, fuzzyEmail: false });
dashboardMarkdown.validateLink = url => /^https?:\/\//i.test(url) && URL.canParse(url);
const markdownContainers = new Set([
  "p", "strong", "em", "s", "blockquote", "ol", "ul", "li", "a",
  "h1", "h2", "h3", "h4", "h5", "h6", "table", "thead", "tbody", "tr", "th", "td",
]);

function renderMarkdown(text, renderText = value => value) {
  const root = document.createElement("div");
  root.className = "markdown";
  const append = (host, tokens) => {
    for (const token of tokens) {
      if (token.hidden) continue;
      if (token.type === "inline") {
        append(host, token.children);
      } else if (token.type === "softbreak" || token.type === "hardbreak") {
        host.append(document.createElement("br"));
      } else if (token.type === "hr") {
        host.append(document.createElement("hr"));
      } else if (token.type === "code_inline" || token.type === "code_block" || token.type === "fence") {
        const code = document.createElement("code");
        code.textContent = token.content;
        if (token.type === "code_inline") host.append(code);
        else host.appendChild(document.createElement("pre")).append(code);
      } else if (token.type === "image") {
        // Keep the description visible without requesting an external resource.
        host.append(token.content || token.attrGet("src"));
      } else if (markdownContainers.has(token.tag)) {
        if (token.nesting < 0) {
          host = host.parentElement;
          continue;
        }
        host = host.appendChild(document.createElement(token.tag));
        if (token.tag === "ol" && token.attrGet("start")) host.start = Number(token.attrGet("start"));
        if (token.tag === "a") {
          host.href = token.attrGet("href");
          host.target = "_blank";
          host.rel = "noopener noreferrer";
        }
      } else if (token.content) {
        host.append(host.closest("a") ? token.content : renderText(token.content));
      }
    }
  };
  // A single paragraph is already a block. Avoid extra blank lines between status entries.
  const tokens = dashboardMarkdown.parse(text, {});
  if (!tokens.length) root.append(renderText(text));
  else if (tokens.length === 3 && tokens[0].type === "paragraph_open") append(root, tokens[1].children);
  else append(root, tokens);
  return root;
}
