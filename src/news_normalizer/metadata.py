import json
from html.parser import HTMLParser


class MetadataParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.metadata = {
            "jsonLd": [],
            "openGraph": {},
            "twitter": {},
            "meta": {},
            "canonical": None,
            "language": None,
        }
        self.in_json_ld = False
        self.script_parts = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "html":
            self.metadata["language"] = attributes.get("lang")
        if tag == "link" and "canonical" in (attributes.get("rel") or "").lower().split():
            self.metadata["canonical"] = attributes.get("href")
        if tag == "meta":
            key = attributes.get("property") or attributes.get("name")
            value = attributes.get("content")
            if key and value:
                if key.startswith("og:"):
                    self.metadata["openGraph"][key] = value
                elif key.startswith("twitter:"):
                    self.metadata["twitter"][key] = value
                else:
                    self.metadata["meta"][key] = value
        if tag == "script" and "ld+json" in (attributes.get("type") or "").lower():
            self.in_json_ld = True
            self.script_parts = []

    def handle_data(self, data):
        if self.in_json_ld:
            self.script_parts.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.in_json_ld:
            self.in_json_ld = False
            try:
                parsed = json.loads("".join(self.script_parts))
                self.metadata["jsonLd"].append(parsed)
            except (json.JSONDecodeError, ValueError):
                pass
            self.script_parts = []


def extract_page_metadata(html):
    parser = MetadataParser()
    parser.feed(html)
    return parser.metadata
