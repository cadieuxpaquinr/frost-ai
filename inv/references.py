"""Populate local reference cache from Canadian front images."""

from pathlib import Path
import duckdb, subprocess, time, cv2


def fetch(folder, limit):
    folder = Path(folder)
    folder.mkdir(exist_ok=True, parents=True)
    count = 0
    rows = duckdb.sql("""select code, min(i.imgid) from 'canada.parquet', unnest(images) u(i)
 where i.key like 'front%' and regexp_full_match(code,'[0-9]{13}') and i.imgid is not null
 group by code order by code""").fetchall()
    for code, num in rows:
        dest = folder / (code + ".jpg")
        if dest.exists():
            continue
        tmp = dest.with_suffix(".part.jpg")
        url = f"https://images.openfoodfacts.org/images/products/{code[:3]}/{code[3:6]}/{code[6:9]}/{code[9:]}/{int(num)}.400.jpg"
        if (
            subprocess.call(["curl", "-fsSL", "--max-time", "20", url, "-o", str(tmp)])
            == 0
            and cv2.imread(str(tmp)) is not None
        ):
            tmp.replace(dest)
            count += 1
        else:
            tmp.unlink(missing_ok=True)
        if limit and count >= limit:
            break
        time.sleep(0.5)
    return count
