from pathlib import Path


SAMPLE_LINES = [
    "житель жителем жители",
    "дом дома домом",
    "домой домой",
    "кот котом коты",
    "жителя дом кота",
    "",
    "житель, дом, кот",
]


def main() -> None:
    output_path = Path("sample.txt")

    with output_path.open("w", encoding="utf-8") as target:
        for _ in range(100):
            for line in SAMPLE_LINES:
                target.write(line)
                target.write("\n")

    print(f"Sample file created: {output_path}")


if __name__ == "__main__":
    main()
