"""
Basic test for the nano module
"""

import json
import unittest
from decimal import Decimal
from unittest.mock import patch

from i3pystatus import nano

GENESIS = "nano_3t6k35gi95xu6tergt6p69ck76ogmitsa8mnijtpxm9fkcm736xtoncuohr3"

PRICE_CONTENT = json.dumps({"market_data": {
    "current_price": {"usd": 1.5},
    "high_24h": {"usd": 1.6},
    "low_24h": {"usd": 1.4},
    "total_volume": {"usd": 1000},
}}).encode("utf-8")

BALANCE_CONTENT = json.dumps(
    {"balance": "1500000000000000000000000000000", "receivable": "0"}
).encode("utf-8")
HISTORY_CONTENT = json.dumps({"account": GENESIS, "history": [{
    "type": "receive", "account": GENESIS,
    "amount": "500000000000000000000000000000",
    "local_timestamp": "1700000000", "height": "42",
}]}).encode("utf-8")


class NanoTest(unittest.TestCase):

    def test_address_validation(self):
        self.assertTrue(nano.is_valid_address(GENESIS))
        self.assertTrue(nano.is_valid_address("xrb_" + GENESIS[5:]))
        self.assertFalse(nano.is_valid_address(GENESIS[:-1] + "1"))
        self.assertFalse(nano.is_valid_address("ban_" + GENESIS[5:]))

    def test_raw_to_xno(self):
        self.assertEqual(nano.raw_to_xno("1000000000000000000000000000000"), 1)
        self.assertEqual(nano.raw_to_xno("325586539664609129644855132177"),
                         Decimal("0.325586539664609129644855132177"))

    @patch('i3pystatus.core.util.internet.check_connection', return_value=True)
    @patch('i3pystatus.nano.urllib.request.urlopen', autospec=True)
    def test_run(self, urlopen, check_connection):
        urlopen.return_value.read.return_value = PRICE_CONTENT
        i3nano = nano.Nano()
        i3nano.run()
        self.assertEqual(i3nano.output['full_text'], 'Ӿ 1.5')
        self.assertEqual(urlopen.call_args[0][0],
                         "https://api.coingecko.com/api/v3/coins/nano")

    @patch('i3pystatus.core.util.internet.check_connection', return_value=True)
    @patch('i3pystatus.nano.urllib.request.urlopen', autospec=True)
    def test_wallet(self, urlopen, check_connection):
        urlopen.return_value.read.side_effect = [
            PRICE_CONTENT, BALANCE_CONTENT, HISTORY_CONTENT]
        i3nano = nano.Nano(
            wallet_addresses=[GENESIS],
            format="{balance_xno} {balance_fiat} {last_tx_type} "
                   "{last_tx_value}")
        i3nano.run()
        self.assertEqual(i3nano.output['full_text'],
                         '1.50 2.25 recv 0.500000000000000000000000000000')
        rpc_calls = [json.loads(c[0][0].data.decode("utf-8"))
                     for c in urlopen.call_args_list[1:]]
        self.assertEqual(rpc_calls[0],
                         {"action": "account_balance", "account": GENESIS})
        self.assertEqual(rpc_calls[1]["action"], "account_history")
        self.assertEqual(urlopen.call_args_list[1][0][0].full_url,
                         "https://nanoslo.0x.no/proxy")

    @patch('i3pystatus.core.util.internet.check_connection', return_value=True)
    @patch('i3pystatus.nano.urllib.request.urlopen', autospec=True)
    def test_receivable_of_unopened_account(self, urlopen, check_connection):
        # never opened, 1234567890123456789012345678901 raw (above 2**53)
        # sent to it and not received yet
        unopened = json.dumps({
            "balance": "0", "pending": "1234567890123456789012345678901",
            "receivable": "1234567890123456789012345678901",
        }).encode("utf-8")
        no_history = json.dumps({"account": GENESIS, "history": ""})
        urlopen.return_value.read.side_effect = [
            PRICE_CONTENT, unopened, no_history.encode("utf-8")]
        i3nano = nano.Nano(wallet_addresses=[GENESIS],
                           format="{balance_xno} {receivable_xno}")
        i3nano.run()
        self.assertEqual(i3nano.output['full_text'], '0.00 1.23')

    @patch('i3pystatus.core.util.internet.check_connection', return_value=True)
    @patch('i3pystatus.nano.urllib.request.urlopen', autospec=True)
    def test_node_error_is_not_a_zero_balance(self, urlopen, check_connection):
        # nodes answer errors with HTTP 200, e.g. once the rate limit is hit
        node_error = json.dumps({"error": "Too many requests"}).encode("utf-8")
        urlopen.return_value.read.side_effect = [PRICE_CONTENT, node_error]
        i3nano = nano.Nano(wallet_addresses=[GENESIS],
                           format="{balance_xno}")
        with self.assertRaisesRegex(ValueError, "Too many requests"):
            i3nano.run()


if __name__ == '__main__':
    unittest.main()
