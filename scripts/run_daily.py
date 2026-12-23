import csv
import hashlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

DATA_DIR = Path("data")
PORTFOLIO_PATH = DATA_DIR / "portfolio.csv"
SNAPSHOT_PATH = DATA_DIR / "snapshot.json"
CACHE_DIR = DATA_DIR / "cache"


@dataclass
class Row:
    code: str
    name: str
    style: str
    shares: int
    avg_cost: float
    last_price: float
    take_profit_pct: float
    stop_loss_pct: float
    rev_yoy: float
    op_income_yoy: float
    ocf_positive: bool
    payout_ratio: float
    per: float
    pbr: float
    downgrade: bool

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def parse_bool(val: str) -> bool:
        return str(val).strip().lower() in {"1", "true", "yes", "y"}


def load_portfolio(path: Path) -> list[Row]:
    rows: list[Row] = []
    with path.open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            rows.append(
                Row(
                    code=r["code"].strip(),
                    name=r["name"].strip(),
                    style=r["style"].strip().lower(),
                    shares=int(r["shares"]),
                    avg_cost=float(r["avg_cost"]),
                    last_price=float(r["last_price"]),
                    take_profit_pct=float(r["take_profit_pct"]),
                    stop_loss_pct=float(r["stop_loss_pct"]),
                    rev_yoy=float(r["rev_yoy"]),
                    op_income_yoy=float(r["op_income_yoy"]),
                    ocf_positive=parse_bool(r["ocf_positive"]),
                    payout_ratio=float(r["payout_ratio"]),
                    per=float(r["per"]),
                    pbr=float(r["pbr"]),
                    downgrade=parse_bool(r["downgrade"]),
                )
            )
    return rows


def fetch_irbank_html_cached(code: str, delay_sec: float = 1.5) -> str | None:
    """日次キャッシュ付きHTML取得（構造変更時はパーサ側のみ差し替え）。"""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    day_key = time.strftime("%Y%m%d")
    cache_file = CACHE_DIR / f"{code}_{day_key}.html"
    if cache_file.exists():
        return cache_file.read_text(encoding="utf-8", errors="ignore")

    url = f"https://irbank.net/{code}"
    req = Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; DailyMonitor/1.0)"})
    try:
        with urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        cache_file.write_text(html, encoding="utf-8")
        time.sleep(delay_sec)
        return html
    except (URLError, TimeoutError):
        return None


def evaluate_signal(row: Row) -> tuple[str, list[str]]:
    reasons: list[str] = []
    pnl_pct = ((row.last_price - row.avg_cost) / row.avg_cost * 100.0) if row.avg_cost > 0 else 0.0

    # 1. 売却・警戒（優先）
    if row.downgrade:
        reasons.append("下方修正/減配フラグあり")
    if row.shares > 0 and pnl_pct <= row.stop_loss_pct:
        reasons.append(f"損切りライン到達 ({pnl_pct:.1f}% <= {row.stop_loss_pct:.1f}%)")
    if row.style == "dividend" and row.payout_ratio > 85.0:
        reasons.append(f"配当性向過大 ({row.payout_ratio:.1f}%)")
    if row.style == "growth" and row.op_income_yoy < 0:
        reasons.append(f"営業減益 ({row.op_income_yoy:.1f}%)")
    if reasons:
        return "SELL_REVIEW", reasons

    if row.shares > 0 and pnl_pct >= row.take_profit_pct:
        return "TRIM_REVIEW", [f"利確目標到達 ({pnl_pct:.1f}% >= {row.take_profit_pct:.1f}%)"]

    # 2. 購入候補
    if row.shares == 0:
        if row.style == "dividend" and row.ocf_positive and row.payout_ratio <= 60 and row.rev_yoy >= 0:
            return "BUY_CANDIDATE", ["高配当条件合致"]
        if row.style == "growth" and row.rev_yoy >= 15 and row.op_income_yoy >= 20 and row.ocf_positive:
            return "BUY_CANDIDATE", ["グロース条件合致"]
        if row.style == "value" and row.per <= 12 and row.pbr <= 1.0 and row.ocf_positive:
            return "BUY_CANDIDATE", ["バリュー条件合致"]

    return "HOLD", [f"損益 {pnl_pct:+.1f}%"]


def notify_slack(text: str) -> None:
    webhook = os.environ.get("SLACK_WEBHOOK_URL", "").strip()
    if not webhook:
        print(text)
        return
    payload = json.dumps({"text": text}).encode("utf-8")
    req = Request(webhook, data=payload, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=10):
        pass


def main() -> None:
    rows = load_portfolio(PORTFOLIO_PATH)
    prev_snapshot: dict[str, dict] = {}
    if SNAPSHOT_PATH.exists():
        prev_snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))

    next_snapshot: dict[str, dict] = {}
    alerts: list[str] = []

    for row in rows:
        html = fetch_irbank_html_cached(row.code)
        html_hash = hashlib.sha256(html.encode("utf-8")).hexdigest()[:12] if html else "FETCH_FAIL"

        signal, reasons = evaluate_signal(row)
        record = row.to_dict()
        record["signal"] = signal
        record["html_hash"] = html_hash
        next_snapshot[row.code] = record

        prev = prev_snapshot.get(row.code)
        changed_fields = []
        if prev:
            for k in ["last_price", "rev_yoy", "op_income_yoy", "payout_ratio", "downgrade", "signal", "html_hash"]:
                if prev.get(k) != record.get(k):
                    changed_fields.append(k)
        else:
            changed_fields.append("NEW")

        if signal != "HOLD" or changed_fields:
            alerts.append(
                f"• *{row.code} {row.name}* [{row.style}] -> `{signal}` "
                f"({', '.join(reasons)}) | 差分: {', '.join(changed_fields)}"
            )

    SNAPSHOT_PATH.write_text(json.dumps(next_snapshot, ensure_ascii=False, indent=2), encoding="utf-8")

    if alerts:
        header = f"*IRBANK 日次シグナル通知* ({time.strftime('%Y-%m-%d %H:%M JST')})\n"
        notify_slack(header + "\n".join(alerts))
    else:
        print("変化・要確認シグナルなし")


if __name__ == "__main__":
    main()
