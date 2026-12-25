import hashlib
import json
import urllib.request
from decimal import Decimal

from i3pystatus import IntervalModule
from i3pystatus.core.util import internet, require, user_open

ADDRESS_ALPHABET = "13456789abcdefghijkmnopqrstuwxyz"


def raw_to_xno(raw):
    """Convert an amount in raw (1 XNO = 10^30 raw) to XNO, exactly."""
    value = int(raw)
    sign = "-" if value < 0 else ""
    digits = str(abs(value)).rjust(31, "0")
    return Decimal("{}{}.{}".format(sign, digits[:-30], digits[-30:]))


def _base32_decode(text):
    bits = 0
    for char in text:
        bits = (bits << 5) | ADDRESS_ALPHABET.index(char)
    return bits


def is_valid_address(address):
    """Validate a nano_/xrb_ address, including its BLAKE2b checksum."""
    if address.startswith("nano_"):
        body = address[5:]
    elif address.startswith("xrb_"):
        body = address[4:]
    else:
        return False
    if len(body) != 60 or body[0] not in "13":
        return False
    if any(char not in ADDRESS_ALPHABET for char in body):
        return False
    # First 52 characters: 4 leading zero bits + 256 bit public key.
    key = (_base32_decode(body[:52]) & ((1 << 256) - 1)).to_bytes(32, "big")
    checksum = _base32_decode(body[52:]).to_bytes(5, "big")
    # Last 8 characters: reversed 5 byte BLAKE2b digest of the public key.
    return hashlib.blake2b(key, digest_size=5).digest()[::-1] == checksum


class Nano(IntervalModule):

    """
    This module fetches and displays current Nano (XNO) market prices and
    optionally monitors the balance of a list of user-specified wallet
    addresses (``nano_`` or legacy ``xrb_``). Market data is pulled from the
    CoinGecko API <https://api.coingecko.com/api/v3/coins/nano>.
    Account data is pulled from a Nano node RPC
    <https://docs.nano.org/commands/rpc-protocol/>; the node is set with the
    ``node`` setting and its answers are trusted as they are.

    .. rubric:: Available formatters

    * {last_price}
    * {high_24h}
    * {low_24h}
    * {volume}
    * {status}
    * {last_tx_type}
    * {last_tx_addr}
    * {last_tx_value}
    * {balance_xno}
    * {balance_fiat}
    * {receivable_xno} (XNO sent to the addresses but not received yet;
      for an address that was never opened, this is all it holds)
    * {symbol}

    """

    settings = (
        ("format", "Format string used for output."),
        ("currency", "Base fiat currency used for pricing."),
        ("wallet_addresses", "List of wallet address(es) to monitor."),
        ("node", "URL of the Nano node RPC used for account data."),
        ("color", "Standard color"),
        ("colorize", "Enable color change on price increase/decrease"),
        ("color_up", "Color for price increases"),
        ("color_down", "Color for price decreases"),
        ("interval", "Update interval."),
        ("symbol", "Symbol for the Nano sign"),
        "status"
    )
    format = "{symbol} {status}{last_price}"
    currency = "USD"
    symbol = "Ӿ"
    wallet_addresses = ""
    node = "https://nanoslo.0x.no/proxy"
    color = "#FFFFFF"
    colorize = False
    color_up = "#00FF00"
    color_down = "#FF0000"
    interval = 600
    status = {
        "price_up": "▲",
        "price_down": "▼",
    }

    on_rightclick = ["open_something", "https://docs.nano.org/"]

    _price_prev = 0

    def _rpc(self, payload):
        request = urllib.request.Request(
            self.node, data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"})
        response = urllib.request.urlopen(request).read().decode("utf-8")
        return json.loads(response)

    def _fetch_price_data(self):
        url = "https://api.coingecko.com/api/v3/coins/nano"
        response = urllib.request.urlopen(url).read().decode("utf-8")
        market = json.loads(response)["market_data"]
        currency = self.currency.lower()
        return {
            "last_price": market["current_price"][currency],
            "high_24h": market["high_24h"][currency],
            "low_24h": market["low_24h"][currency],
            "volume": market["total_volume"][currency],
        }

    @require(internet)
    def run(self):
        fdict = self._fetch_price_data()
        fdict["symbol"] = self.symbol

        if self._price_prev and fdict["last_price"] > self._price_prev:
            color = self.color_up
            fdict["status"] = self.status["price_up"]
        elif self._price_prev and fdict["last_price"] < self._price_prev:
            color = self.color_down
            fdict["status"] = self.status["price_down"]
        else:
            color = self.color
            fdict["status"] = ""
        self._price_prev = fdict["last_price"]

        if not self.colorize:
            color = self.color

        if self.wallet_addresses:
            balance_raw = 0
            receivable_raw = 0
            last_tx = None
            for address in self.wallet_addresses:
                if not is_valid_address(address):
                    continue
                account = self._rpc({"action": "account_balance",
                                     "account": address})
                # A node answers an error (a rate limit, a bad request) with
                # HTTP 200 and an "error" field and no balance: fail instead
                # of showing 0.
                if "error" in account or "balance" not in account:
                    raise ValueError("Nano node error for {}: {}".format(
                        address, account.get("error", "no balance")))
                balance_raw += int(account["balance"])
                receivable_raw += int(account.get("receivable")
                                      or account.get("pending") or "0")
                history = self._rpc({"action": "account_history",
                                     "account": address, "count": "1"})
                entries = history.get("history") or []
                for entry in entries:
                    stamp = int(entry.get("local_timestamp", 0))
                    if last_tx is None or \
                            stamp > int(last_tx.get("local_timestamp", 0)):
                        last_tx = entry

            balance_xno = raw_to_xno(balance_raw)
            fdict["balance_xno"] = round(balance_xno, 2)
            balance_fiat = balance_xno * Decimal(str(fdict["last_price"]))
            fdict["balance_fiat"] = round(balance_fiat, 2)
            fdict["receivable_xno"] = round(raw_to_xno(receivable_raw), 2)
            if last_tx:
                fdict["last_tx_addr"] = last_tx.get("account", "")
                fdict["last_tx_value"] = raw_to_xno(last_tx.get("amount", "0"))
                if last_tx.get("type") == "receive":
                    fdict["last_tx_type"] = "recv"
                else:
                    fdict["last_tx_type"] = "sent"

        self.data = fdict
        self.output = {
            "full_text": self.format.format(**fdict),
            "color": color,
        }

    def open_something(self, url_or_command):
        """
        Wrapper function, to pass the arguments to user_open
        """
        user_open(url_or_command)
