"""Export and caption burning run in their own processes."""
import json
import sys

from . import render
from .config import EditRules


def main(path):
    args = json.load(open(path, encoding="utf-8"))
    rules = EditRules.from_dict(args.get("rules"))
    mode = args.get("mode", "export")
    if mode == "captions":
        cap = render.burn_captions_chunked(args["parts"], args["durations"], args["beats"],
                                         rules, args["workdir"], args["cap_video"],
                                         chunk_seconds=args.get("chunk_seconds", 150.0))
        render.mux_audio(cap, args["out"], args["final"])
        print("RESULT " + json.dumps({"out": args["final"], "loud": {}}))
        return
    out, loud = render.build_final(args["parts"], args["narration"], args.get("music"),
                                   rules, args["workdir"], args["out"],
                                   beats=args.get("beats"))
    print("RESULT " + json.dumps({"out": out, "loud": loud}))


if __name__ == "__main__":
    main(sys.argv[1])
