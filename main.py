"""BTC 24h race bot — core long + 55/55 bps churn (btc-race-24h-20261201-1800).

STRATEGI (dok block A — ringkasan desain, angka dari DESIGN-SPEC dev):
- Kompetisi: race BTC 24 jam, $100, deadline 3 Des 01:00 WIB. $1.000 paper,
  cbBTC (CBBTC) 1-menit bars, long-only, fee 4+2 bps + impact, fill di open
  bar berikutnya, max 16 order/reply, min notional $1, dev gate PnL > $0,
  syarat race >= 1 trade dan maxDD <= 25%.
- Core: beli 100% cash ($1.000) di bar pertama yang bisa ditradingkan.
- Churn: jual slice $400 saat close naik >= 55 bps dari harga trade terakhir;
  beli kembali slice $400 saat close turun >= 55 bps dari harga trade terakhir.
  Jangan pernah jual posisi di bawah nilai $300 (floor).
- Dev window baru (30 Nov 18:00 -> 1 Des 18:00 UTC, drift +2,87%): net PnL
  +$14,15, 5 trade, maxDD 1,76%, fee $1,13. Window lama (race 24 jam pertama):
  +$8,94, 10 trade, maxDD 1,63%. Kandidat ini dipilih karena ROBUST di kedua
  window (plateau 50-65 bps semua positif); varian asimetris 70/40 dan
  re-entry +30bp DITOLAK karena runtuh di window lama (overfit).
- max_slippage_bps = 100 di semua order. Satu order per reply. Deterministik
  penuh: aritmetika integer saja, tanpa jam/waktu, tanpa random.
"""

# DOK BLOCK B — catatan implementasi + risiko (ditambah di Turn 2).
# Aturan floor memakai NILAI BUKU posisi (_pos_value: jumlah notional trade,
# hanya berubah saat order dikirim), BUKAN mark-to-market (qty x close).
# Alasan: setelah jual sampai floor $300, harga yang terus naik membuat nilai
# mark-to-market merangkak di atas $300, sehingga sell_value kecil (beberapa
# dolar) lolos ambang $1 dan memicu jualan receh berulang — tiap jualan receh
# memperbarui last_px sehingga rantai trigger terus berlanjut. Terukur di
# grade-local v1 (sebelum perbaikan): 16 trade / PnL +$10,67 / fee $2,34,
# padahal target dev 5 trade / +$14,15 / fee $1,13. Dengan nilai buku, posisi
# di floor bernilai tepat $300 dan sell_value = 0 sampai ada buy-back.
# Sell qty memakai CEILING division: qty = -(-sell_value * 10**7 // close),
# supaya nilai jual tidak jatuh di bawah $1 (pelajaran race 4 jam; di sini
# min notional $1, floor division pun aman, tapi ceiling dipakai tanpa biaya).
# Risiko jujur: PnL live didominasi drift core. Race window -2% -> PnL
# sekitar -$12 (kemungkinan besar di luar top 50); +2% -> +$12-25 (peluang
# top 50 kuat); datar -> +$8-9 (peluang top 50 baik). Dev +$14,15 hanya
# mid-field di papan dev (top ~32,2) — hadiah ditentukan race window 3-4 Des.

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
SLICE = 400_000_000        # $400 per churn slice, dalam quote units
FLOOR = 300_000_000        # jangan jual posisi di bawah nilai $300
MIN_NOTIONAL = 1_000_000   # $1, min notional kompetisi ini
MAX_SLIP = 100             # max_slippage_bps per order
RIP_NUM = 10055            # +55 bps: close * 10000 >= last_px * 10055
DIP_NUM = 9945             # -55 bps: close * 10000 <= last_px * 9945

_last_px = None
_pos_value = 0             # nilai buku posisi (quote units), hanya berubah saat trade


def on_batch(state, batch):
    global _last_px, _pos_value
    if state.warming_up:
        return []
    close = state.close(SYMBOL)
    if close is None:
        return []
    holding = state.positions.get(SYMBOL)
    qty = holding.qty if holding is not None else 0
    if qty == 0:
        # Bar pertama: beli 100% cash sebagai core long.
        if state.cash < MIN_NOTIONAL:
            return []
        _last_px = close
        _pos_value = state.cash
        return [{"side": "buy", "symbol": SYMBOL,
                 "notional_quote_units": state.cash,
                 "max_slippage_bps": MAX_SLIP}]
    if _last_px is None:
        _last_px = close
        return []
    if close * 10000 >= _last_px * RIP_NUM:
        # Rip +55 bps: jual slice dari nilai buku, jaga floor $300.
        sell_value = min(SLICE, _pos_value - FLOOR)
        if sell_value < MIN_NOTIONAL:
            return []
        sell_qty = -(-sell_value * 10 ** 7 // close)
        if sell_qty <= 0 or sell_qty > qty:
            return []
        _last_px = close
        _pos_value -= sell_value
        return [{"side": "sell", "symbol": SYMBOL, "qty": sell_qty,
                 "max_slippage_bps": MAX_SLIP}]
    if close * 10000 <= _last_px * DIP_NUM:
        # Dip -55 bps: beli kembali slice, maksimal cash yang ada.
        buy_amt = min(SLICE, state.cash)
        if buy_amt < MIN_NOTIONAL:
            return []
        _last_px = close
        _pos_value += buy_amt
        return [{"side": "buy", "symbol": SYMBOL,
                 "notional_quote_units": buy_amt,
                 "max_slippage_bps": MAX_SLIP}]
    return []


makefun_bars.run(on_batch)
