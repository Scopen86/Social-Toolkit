"""Generate an HTML report grouped by category, brand and model.

Each product card shows its prices, median/P25/P75 baseline and deal flags.
Run with ``--sort median`` (or samples/deals/name) to change the default order;
the generated page also has a sort dropdown.
"""

import argparse
import html
import os
import statistics
import sys
from datetime import datetime

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if ROOT_DIR not in sys.path:
    sys.path.append(ROOT_DIR)

from lib import deal_engine, deals_db

DEFAULT_DEALS_DB = os.path.join(os.path.dirname(__file__), "data", "deals.db")
DEFAULT_OUT = os.path.join(os.path.dirname(__file__), "data", "deal_report.html")
SORT_OPTIONS = ("name", "median", "samples", "deals")


def _vnd(value) -> str:
    if value is None:
        return "—"
    return f"{value:,.0f} ₫"


def _short(text, limit=90) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _group_rows(rows: list[dict]) -> dict:
    """category -> brand -> model -> rows, with sensible fallbacks."""
    tree: dict[str, dict[str, dict[str, list[dict]]]] = {}
    for row in rows:
        category = (row.get("category") or "other").lower()
        brand = (row.get("brand") or "").lower() or "unknown"
        model = row.get("model") or row.get("product_key") or "unknown"
        tree.setdefault(category, {}).setdefault(brand, {}).setdefault(model, []).append(row)
    return tree


def _stats(rows: list[dict], baseline: dict | None) -> dict:
    prices = sorted(row["price"] for row in rows if row.get("price"))
    median = (baseline or {}).get("median_price") or (
        statistics.median(prices) if prices else 0
    )
    return {
        "prices": prices,
        "median": median,
        "p25": (baseline or {}).get("p25_price") or (prices[0] if prices else 0),
        "p75": (baseline or {}).get("p75_price") or (prices[-1] if prices else 0),
        "samples": (baseline or {}).get("sample_count") or len(prices),
        "deals": sum(1 for price in prices if median and price <= median * 0.8),
        "low": prices[0] if prices else 0,
        "high": prices[-1] if prices else 0,
    }


def _model_card(category, brand, model, rows, baseline) -> str:
    stats = _stats(rows, baseline)
    rows_html = []
    for row in sorted(rows, key=lambda r: r.get("price") or 0):
        price = row.get("price")
        flags = []
        if row.get("status") == "SOLD":
            flags.append('<span class="tag sold">SOLD</span>')
        if stats["median"] and price and price <= stats["median"] * 0.8:
            flags.append('<span class="tag deal">DEAL</span>')
        if row.get("is_suspect"):
            flags.append('<span class="tag suspect">SUSPECT</span>')
        if stats["median"] and price and price < stats["median"] * 0.25:
            flags.append('<span class="tag suspect">FAR BELOW</span>')
        link = row.get("url") or ""
        post = html.escape(row.get("post_id") or "")
        link_html = (
            f'<a href="{html.escape(link)}" target="_blank">{post}</a>' if link else post
        )
        rows_html.append(
            "<tr>"
            f"<td class='num'>{_vnd(price)}</td>"
            f"<td>{html.escape(row.get('condition') or '')}</td>"
            f"<td>{html.escape(row.get('intent') or '')}</td>"
            f"<td>{html.escape(row.get('status') or 'NOT SOLD')}</td>"
            f"<td>{html.escape(row.get('source') or '')}</td>"
            f"<td class='msg'>{html.escape(_short(row.get('product_raw') or row.get('message')))}</td>"
            f"<td class='specs'>{html.escape(_short(row.get('specs') or '', 60))}</td>"
            f"<td>{link_html}</td>"
            f"<td>{''.join(flags)}</td>"
            "</tr>"
        )
    return (
        f"<div class='card' data-name='{html.escape(model.lower())}' "
        f"data-median='{stats['median'] or 0}' data-samples='{stats['samples']}' "
        f"data-deals='{stats['deals']}'>"
        "<header>"
        f"<h3>{html.escape(model)}</h3>"
        f"<div class='stats'>n={stats['samples']} · median {_vnd(stats['median'])} · "
        f"P25 {_vnd(stats['p25'])} · P75 {_vnd(stats['p75'])} · "
        f"range {_vnd(stats['low'])}–{_vnd(stats['high'])}"
        + (f" · <b>{stats['deals']} deal(s)</b>" if stats["deals"] else "")
        + "</div></header>"
        "<table><thead><tr><th>Price</th><th>Cond</th><th>Intent</th><th>Status</th><th>Source</th>"
        "<th>Product / text</th><th>Specs</th><th>Post</th><th>Flags</th></tr></thead>"
        f"<tbody>{''.join(rows_html)}</tbody></table>"
        "</div>"
    )


def build_report(db_path: str, min_samples: int = 1) -> str:
    history = deals_db.load_valid_sell_listings(db_path)
    baselines = deal_engine.compute_baselines(history)
    tree = _group_rows(history)

    total_rows = total_deals = 0
    categories_html = []
    for category in sorted(tree):
        brands_html = []
        for brand in sorted(tree[category]):
            cards = []
            for model, rows in tree[category][brand].items():
                if len(rows) < min_samples:
                    continue
                keys = {deal_engine.item_key(row) for row in rows}
                baseline = next(
                    (baselines[key] for key in keys if key in baselines), None
                )
                card = _model_card(category, brand, model, rows, baseline)
                stats = _stats(rows, baseline)
                total_rows += len(rows)
                total_deals += stats["deals"]
                cards.append(card)
            if cards:
                brands_html.append(
                    f"<div class='brand'><h2>{html.escape(brand)}</h2>"
                    f"<div class='models'>{''.join(cards)}</div></div>"
                )
        if brands_html:
            categories_html.append(
                f"<section class='category'><h1>{html.escape(category)}</h1>"
                f"{''.join(brands_html)}</section>"
            )

    generated = datetime.now().strftime("%Y-%m-%d %H:%M")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Deal report</title>
<style>
 body {{ font-family: Segoe UI, system-ui, sans-serif; margin: 24px; background:#f5f6f7; color:#1c1e21; }}
 h1 {{ font-size: 20px; margin: 18px 0 8px; text-transform: capitalize; }}
 h2 {{ font-size: 15px; margin: 12px 0 6px; color:#1877f2; text-transform: capitalize; }}
 h3 {{ font-size: 14px; margin: 0; }}
 .sub {{ color:#606770; margin-bottom: 12px; }}
 .summary {{ display:flex; gap:12px; margin-bottom:20px; }}
 .pill {{ background:#fff; border:1px solid #dddfe2; border-radius:10px; padding:10px 16px; }}
 .pill b {{ font-size:18px; display:block; }}
 .card {{ background:#fff; border:1px solid #dddfe2; border-radius:10px; padding:12px; margin-bottom:10px; }}
 .card header {{ display:flex; justify-content:space-between; align-items:baseline; gap:12px; flex-wrap:wrap; margin-bottom:6px; }}
 .stats {{ color:#606770; font-size:12px; }}
 .brand {{ margin-bottom: 10px; }}
 table {{ width:100%; border-collapse:collapse; font-size:13px; }}
 th, td {{ text-align:left; padding:5px 8px; border-bottom:1px solid #f0f2f5; vertical-align:top; }}
 th {{ color:#606770; font-weight:600; font-size:11px; text-transform:uppercase; }}
 td.num {{ font-variant-numeric: tabular-nums; white-space:nowrap; font-weight:600; }}
 td.msg {{ color:#606770; max-width:320px; }}
 td.specs {{ color:#606770; max-width:180px; }}
 .tag {{ display:inline-block; padding:1px 7px; border-radius:9px; font-size:10px; font-weight:700; margin-right:4px; }}
 .tag.deal {{ background:#e3f9e5; color:#1e7b34; }}
 .tag.suspect {{ background:#fdeaea; color:#b42318; }}
 .tag.sold {{ background:#eef1f5; color:#3a4b5c; }}
 a {{ color:#1877f2; text-decoration:none; }}
 .toolbar {{ position:sticky; top:0; background:#f5f6f7; padding:8px 0; z-index:5; }}
</style>
<script>
 function sortModels(mode) {{
   document.querySelectorAll('.models').forEach(container => {{
     const cards = Array.from(container.children);
     const value = card => {{
       if (mode === 'name') return card.dataset.name;
       return -parseFloat(card.dataset[mode] || 0);
     }};
     cards.sort((a, b) => {{
       const va = value(a), vb = value(b);
       return va < vb ? -1 : va > vb ? 1 : 0;
     }});
     cards.forEach(card => container.appendChild(card));
   }});
 }}
</script>
</head><body>
<h1>Deal report</h1>
<div class="sub">Generated {generated} · {html.escape(db_path)}</div>
<div class="summary">
 <div class="pill"><b>{len(tree)}</b>categories</div>
 <div class="pill"><b>{total_rows}</b>priced listings</div>
 <div class="pill"><b>{total_deals}</b>deal candidates</div>
</div>
<div class="toolbar">Sort models by:
 <select onchange="sortModels(this.value)">
  <option value="median">median price</option>
  <option value="samples">samples</option>
  <option value="deals">deals</option>
  <option value="name">name</option>
 </select>
</div>
{''.join(categories_html)}
</body></html>"""


def _sort_html(report: str, mode: str) -> str:
    """Apply an initial model order by setting the select's default option."""
    return report.replace(
        f'<option value="{mode}">', f'<option value="{mode}" selected>', 1
    )


def main():
    parser = argparse.ArgumentParser(
        description="Render a category > brand > model pricing and deal report"
    )
    parser.add_argument("--deals_db", default=DEFAULT_DEALS_DB)
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--min-samples", type=int, default=1)
    parser.add_argument("--sort", choices=SORT_OPTIONS, default="median")
    parser.add_argument("--open", action="store_true", help="Open the report after writing")
    args = parser.parse_args()

    report = _sort_html(build_report(args.deals_db, args.min_samples), args.sort)
    with open(args.out, "w", encoding="utf-8") as file:
        file.write(report)
    print(
        f"Report written to {args.out} "
        f'({report.count("class=\'card\'")} model cards)'
    )
    if args.open:
        os.startfile(args.out)


if __name__ == "__main__":
    main()
