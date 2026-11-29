import argparse
import json
import sys
from pathlib import Path

from .pipeline import ExtractionError, extract_news


def main():
    parser = argparse.ArgumentParser(description="Normaliza una URL de noticia a dos objetos JSON.")
    parser.add_argument("url", help="URL del artículo")
    parser.add_argument("--output", help="Archivo donde guardar el JSON")
    args = parser.parse_args()

    try:
        data = extract_news(args.url)
        output = json.dumps(data, ensure_ascii=False, indent=2)
        if args.output:
            Path(args.output).write_text(output + "\n", encoding="utf-8")
        else:
            print(output)
    except (ExtractionError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
