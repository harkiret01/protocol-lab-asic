"""Standard-library checks. No simulator or decoder installation required."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from sigrok_capture import clock_trace, read_legacy
from sigrok_check import Trace, annotation_text, compare_pair, discrepancies, freeze_pin, write_vcd
from sigrok_vectors import CASES, DECODERS, select_cases, validate_table


class VcdTest(unittest.TestCase):
    def test_resolved_levels_time_grid_and_end(self):
        trace = Trace(((0, 3), (25_000, 2), (38_000, 6), (52_000, 4), (91_000, 7)), 120_000)
        with TemporaryDirectory() as temp:
            path = Path(temp) / "capture.vcd"
            write_vcd(path, trace, (0, 1))
            self.assertEqual(path.read_text(), (
                '$timescale 10 ns $end\n$scope module probe $end\n'
                '$var wire 1 ! p0 $end\n$var wire 1 " p1 $end\n'
                '$upscope $end\n$enddefinitions $end\n#0\n$dumpvars\n1!\n1"\n$end\n'
                '#3\n0!\n#5\n0"\n#9\n1!\n1"\n#12\n'
            ))

    def test_coincident_samples_are_coalesced(self):
        trace = Trace(((0, 0), (14_000, 1), (16_000, 3), (18_000, 2)), 22_000)
        with TemporaryDirectory() as temp:
            path = Path(temp) / "capture.vcd"
            write_vcd(path, trace, (0, 1))
            self.assertTrue(path.read_text().endswith('#1\n1!\n#2\n0!\n1"\n'))

    def test_stuck_probe_preserves_other_pins_and_duration(self):
        trace = Trace(((0, 3), (25_000, 2), (50_000, 1), (75_000, 2)), 100_000)
        damaged = freeze_pin(trace, 0, 2)
        self.assertEqual(damaged.rows, ((0, 3), (25_000, 2), (50_000, 0), (75_000, 2)))
        self.assertEqual(damaged.end_ps, trace.end_ps)
        with self.assertRaisesRegex(ValueError, "no transition"):
            freeze_pin(trace, 0, 4)

    def test_reject_invalid_traces(self):
        for rows, end in (((), 100_000), (((1, 0),), 100_000), (((0, 256),), 100_000),
                          (((0, 0), (0, 2)), 100_000), (((0, 1), (100_001, 0)), 100_000)):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                Trace(rows, end)

    def test_read_resolved_legacy_trace_with_explicit_end(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "legacy.csv"
            path.write_text("S,1,100.001,3\nS,1,125.501,2\nE,1,250.001,2\nS,2,251.001,3\n")
            self.assertEqual(read_legacy(path, 1), Trace(((0, 3), (25_500, 2)), 150_000))
            with self.assertRaisesRegex(ValueError, "missing start/end"):
                read_legacy(path, 2)

    def test_cycle_capture_uses_resolved_bus_and_requires_clean_halt(self):
        rows = [{"cycle": 0, "bus": 3, "pins": 0},
                {"cycle": 4, "bus": 2, "pins": 0, "done": 1, "running": 0, "fault": 0, "oe": 0}]
        self.assertEqual(clock_trace(rows, 25_000), Trace(((0, 3), (100_000, 2)), 100_000))
        rows[-1]["fault"] = 4
        with self.assertRaisesRegex(ValueError, "did not halt"):
            clock_trace(rows, 25_000)


class ComparisonTest(unittest.TestCase):
    def test_cli_text_prefix_and_hex_are_parsed(self):
        line = '12-23 uart-1: "96"'
        self.assertEqual(list(annotation_text(line)), [("uart", "96")])
        self.assertEqual(discrepancies(select_cases("uart_tx")[0], line), [])

    def test_wrong_missing_or_extra_values_fail(self):
        case = select_cases("uart_tx")[0]
        for wrong in ("", "uart-1: 97", "uart-1: 196", "spi-1: 96", "uart-1: 96\nuart-1: 00"):
            with self.subTest(wrong=wrong):
                self.assertTrue(discrepancies(case, wrong))

    def test_diagnostic_fails_even_with_good_payload(self):
        case = select_cases("uart_tx")[0]
        for annotation in ("Warning: invalid frame", "Parity error", "Bad CRC", "Checksum mismatch"):
            with self.subTest(annotation=annotation):
                self.assertTrue(discrepancies(case, f"uart-1: 96\nuart-1: {annotation}"))

    def test_baseline_and_mutation_both_matter(self):
        case = select_cases("uart_tx")[0]
        good = "uart-1: 96"
        self.assertEqual(compare_pair(case, good, "uart-1: 97"), [])
        self.assertEqual(compare_pair(case, good, "uart-1: 96\nuart-1: Frame error"), [])
        self.assertTrue(compare_pair(case, good, good))
        self.assertTrue(compare_pair(case, "uart-1: 95", "uart-1: 97"))

    def test_i2c_orders_address_data_acks_and_stop(self):
        case = select_cases("i2c_read_100k")[0]
        events = ["Start", "Address write: 50", "ACK", "Data write: 10", "ACK", "Start repeat",
                  "Address read: 50", "ACK", "Data read: 5A", "NACK", "Stop"]
        good = "\n".join("i2c-1: " + event for event in events)
        self.assertEqual(discrepancies(case, good), [])
        self.assertTrue(discrepancies(case, good.replace("NACK", "ACK")))
        self.assertTrue(discrepancies(case, good.replace("Start repeat", "Start")))
        self.assertTrue(discrepancies(case, good.replace("i2c-1: Stop", "")))

    def test_complete_decoder_table_and_filtering(self):
        validate_table()
        self.assertEqual(len({case.name for case in CASES}), len(CASES))
        self.assertEqual({case.decoder for case in CASES}, set(DECODERS))
        self.assertEqual(len(select_cases("usb")), 4)
        self.assertEqual(len(select_cases("spi")), 8)
        self.assertEqual(len(select_cases("spi_device")), 4)
        self.assertEqual(len(select_cases("spi_device_mode0")), 1)
        self.assertFalse(select_cases("absent"))


if __name__ == "__main__":
    unittest.main()
