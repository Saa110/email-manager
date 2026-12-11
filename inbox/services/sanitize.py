"""Make untrusted email HTML safe to display.

Three layers of defence:
1. nh3 (Rust "ammonia" sanitizer) strips scripts, event handlers, forms, iframes...
2. The view serves it with a strict Content-Security-Policy: no scripts at all, and
   remote images/CSS backgrounds blocked unless you click "Load images" (blocks
   tracking pixels and CSS url() leaks).
3. The page shows it in a sandboxed <iframe> without allow-scripts/allow-same-origin.
"""

import html as html_lib

import nh3

TAGS = {
    "a", "abbr", "b", "blockquote", "br", "caption", "center", "code", "col", "colgroup",
    "dd", "del", "div", "dl", "dt", "em", "font", "h1", "h2", "h3", "h4", "h5", "h6", "hr",
    "i", "img", "ins", "li", "ol", "p", "pre", "q", "s", "small", "span", "strike", "strong",
    "sub", "sup", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "u", "ul",
}
COMMON_ATTRS = {
    "style", "class", "align", "valign", "width", "height", "bgcolor", "color", "border",
    "cellpadding", "cellspacing", "dir", "title", "colspan", "rowspan", "face", "size",
}
ATTRIBUTES = {
    "*": COMMON_ATTRS,
    "a": {"href", "name"},
    "img": {"src", "alt"},
}


def clean_html(html: str) -> str:
    return nh3.clean(
        html,
        tags=TAGS,
        clean_content_tags={"script", "style", "title", "head"},
        attributes=ATTRIBUTES,
        url_schemes={"http", "https", "mailto", "cid", "data"},
        link_rel="noopener noreferrer nofollow",
        set_tag_attribute_values={"a": {"target": "_blank"}},
        strip_comments=True,
    )


def text_to_html(text: str) -> str:
    return f'<pre style="white-space:pre-wrap;font:inherit">{html_lib.escape(text)}</pre>'


def email_document(html_body: str, text_body: str) -> str:
    body = clean_html(html_body) if html_body else text_to_html(text_body or "(empty message)")
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        "<meta name='referrer' content='no-referrer'>"
        "<style>body{font:14px/1.55 -apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;"
        "color:#18181b;margin:16px;word-wrap:break-word;background:#fff}"
        "img{max-width:100%;height:auto}table{max-width:100%}</style>"
        f"</head><body>{body}</body></html>"
    )
