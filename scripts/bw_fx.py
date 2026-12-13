"""Value network gas locally at UTC daily closes. Never impute missing dates."""
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
import argparse
import json
import urllib.request


def convert(days, candles):
    close = {}
    for stamp, low, high, _, price, volume in candles:
        if stamp % 86400 or not 0 < low <= price <= high or volume <= 0:
            raise ValueError("invalid daily candle")
        day = datetime.fromtimestamp(stamp,timezone.utc).date().isoformat()
        if day in close:
            raise ValueError("duplicate candle")
        close[day] = Decimal(str(price))
    result = []
    for row in days:
        price = close.get(row["date"])
        gas = Decimal(row["gasWei"]) / 10**18
        result.append(dict(date=row["date"], bnbUsd=str(price) if price else None,
                           gasUSD=str(gas * price) if price else None,
                           gasBNBPerDraw=str(gas / row["draws"]) if row["draws"] else None))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary",type=Path)
    parser.add_argument("output",type=Path)
    args = parser.parse_args()
    days = json.loads(args.summary.read_text())["days"]
    if len(days)>299 or days[-1]["date"] >= datetime.now(timezone.utc).date().isoformat():
        parser.error("use at most 299 contiguous complete dates")
    url = ("https://api.exchange.coinbase.com/products/BNB-USD/candles?granularity=86400"
           f"&start={days[0]['date']}&end={days[-1]['date']}T23:59:59Z")
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent":"Pokemon-Card-Observatory/1.0"}), timeout=20) as response:
        candles = json.load(response,parse_float=Decimal)
    value = dict(source=url, method="UTC close", days=convert(days,candles), candles=candles)
    temp = args.output.with_suffix(".tmp")
    temp.write_text(json.dumps(value,indent=2,default=str))
    temp.replace(args.output)
