"""Generate local, synthetic review inputs. No credentials or network."""
import json
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[3] / "data/jev-samples"


def make_samples(root=OUT):
    root.mkdir(parents=True, exist_ok=True)
    names = []
    for index, x in enumerate((400, 290, 180)):
        image = Image.new("RGB", (600, 360), "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((20, 20, 580, 340), outline="black", width=5)
        for y in (80, 180, 280):
            draw.line((50, y, 550, y), fill="#888888", width=2)
        draw.ellipse((180, 120, 300, 240), fill="#dc2323")
        draw.rectangle((x, 85, x + 145, 275), fill="#193963")
        name = f"frame-{index}.png"
        image.save(root / name)
        names.append(name)
    cases = {
        "compare": {
            "images": [names[0], names[2]],
            "questions": {
                "visible": {"type": "choice", "instructions": "빨간 원이 보이는 이미지는 어느 것인가?",
                            "criteria": {"first": "첫 장만", "second": "둘째 장만",
                                         "both": "양쪽 모두", "neither": "양쪽 모두 안 보임"}},
            },
        },
        "sweep": {
            "videos": [{"frames": names, "fps": 1.0}],
            "questions": {
                "change": {"type": "choice", "instructions": "첫 프레임부터 끝까지 빨간 원의 보이는 면적 변화는?",
                           "criteria": {"less": "감소", "more": "증가", "same": "일정", "unknown": "판독 불가"}},
            },
        },
    }
    for name, case in cases.items():
        payload = {"model": "sionic-ai/jev-omni", "state": {"task": "도형 가시성 검사"}, **case}
        (root / f"{name}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    make_samples()
    print(OUT)
