"""Synthetic floor-plan comparison against live OpenGateway Decisions."""
import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from opengateway_decisions import JEV, judge


def sample(name, offset, root):
    image = Image.new("RGB", (800, 520), "white")
    draw = ImageDraw.Draw(image)
    for x in range(80, 760, 80):
        draw.line((x, 35, x, 485), fill="#c6c6c6", width=1)
    for y in range(60, 500, 80):
        draw.line((30, y, 770, y), fill="#c6c6c6", width=1)
    for dx, dy in ([(0, 0), (23, 17)] if offset else [(0, 0)]):
        def wall(*coords):
            path = [(x + dx, y + dy) for x, y in coords]
            draw.line(path, width=5, fill="black")
        wall((350, 460), (80, 460), (80, 60), (720, 60), (720, 460), (440, 460))
        for y in (220, 300):
            wall((80, y), (260, y))
            wall((310, y), (490, y))
            wall((540, y), (720, y))
        for x in (240, 400, 560):
            wall((x, 60), (x, 220))
            wall((x, 300), (x, 460))
        for x in range(100, 201, 10):
            wall((x, 320), (x, 395))
    image.save(root / name)


def run():
    root = HERE.parents[1] / "data/jev-samples"
    root.mkdir(parents=True, exist_ok=True)
    sample("a.png", False, root)
    sample("b.png", True, root)
    questions = {
        "overlay": {
            "type": "choice",
            "instructions": "회색 그리드와 계단 반복선은 무시한다. 벽체 평면 전체가 통째로 복제되어 "
                            "약간 어긋난 채 겹쳐 보이는 그림을 고르라.",
            "criteria": {"first": "첫 장만", "second": "둘째 장만", "both": "둘 다",
                         "neither": "둘 다 아님", "unknown": "판독 불가"},
        }
    }
    for pair, expected in (("ab", "second"), ("ba", "first"), ("aa", "neither"), ("bb", "both")):
        request = {"model": JEV, "state": "평면도 2장", "questions": questions,
                   "images": [letter + ".png" for letter in pair]}
        result = judge(request, media_root=root)
        print(json.dumps({"pair": pair, "expected": expected, "result": result}, ensure_ascii=False))
        if "error_code" in result:
            return 1

    singles = {
        "double": {"type":"noul", "instructions":"외곽을 이루는 굵은 검정 선이 같은 형태로 우하향 평행 이동하여 두 벌로 보이는가? 가는 회색 선은 제외한다."},
        "corner": {"type":"choice", "instructions":"평면의 왼쪽 위 외곽 모서리에 검정 ㄱ자 또는 좌우 반전된 ㄱ자가 몇 개 보이는가? 회색 그리드는 세지 않는다.",
                   "criteria":{"one":"한 개","two":"서로 어긋난 두 개","unknown":"판독 불가"}},
        "overlay": {"type":"choice", "instructions":"외벽·내벽·계단을 포함한 도면 전체가 한 방향으로 약간 이동된 복사본과 겹쳐 있는가?",
                    "criteria":{"single":"한 벌","duplicate":"두 벌 중첩","unknown":"판독 불가"}}
    }
    for name in ("a", "b"):
        request = {"model": JEV, "state": "평면도 1장", "questions": singles, "images": [name + ".png"]}
        result = judge(request, media_root=root)
        print(json.dumps({"image":name,"expected": "single" if name=="a" else "duplicate","result":result}, ensure_ascii=False))
        if "error_code" in result:
            return 1

    for name in ("a", "b"):
        with Image.open(root / f"{name}.png") as sheet:
            patch = sheet.crop((30, 25, 150, 145)).resize((480, 480), Image.Resampling.NEAREST)
            patch.save(root / f"{name}-corner.png")
        loc = {"count": {"type": "choice", "instructions": "검은색 L 모양 선이 몇 개 있습니까? 가느다란 회색 선은 제외합니다.",
                         "criteria": {"one": "하나", "two": "둘", "unknown": "불명확"}}}
        request = {"model": JEV, "state": "모서리 확대", "questions": loc, "images": [f"{name}-corner.png"]}
        result = judge(request, media_root=root)
        print(json.dumps({"corner": name, "expected": "one" if name == "a" else "two", "result": result}, ensure_ascii=False))
        if "error_code" in result:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(run())
