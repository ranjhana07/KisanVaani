import json
import glob

files = glob.glob(
    r"KisanVaani_Assignment\kisanvaani-data-pack\feeds\weather\*.json"
)

print("DISTRICT | DAYS | FIRST DATE | LAST DATE")

for file in files:
    with open(file, encoding="utf-8") as f:
        data = json.load(f)

    forecast = data["forecast"]

    print(
        data["district"],
        "|", len(forecast),
        "|", forecast[0]["date"],
        "|", forecast[-1]["date"]
    )