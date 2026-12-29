"""Regression tests for version-specific sigrok annotation streams."""

from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from sigrok_capture import Trace
from sigrok_check import append_ps2_start, check_case, discrepancies
from sigrok_vectors import select_cases


def annotations(decoder, *texts):
    return "\n".join(f'{decoder}-1: {text}' for text in texts)


class DecoderSettingsTest(unittest.TestCase):
    def test_spi_checks_both_directions_and_rejects_a_swap(self):
        case = select_cases("spi_mode0")[0]
        trace = Trace(((0, 0), (20_000, 2)), 50_000)
        responses = {
            ("spi=mosi-data:warnings", "spi_mode0.vcd"): "A6",
            ("spi=miso-data:warnings", "spi_mode0.vcd"): "9A",
            ("spi=mosi-data:warnings", "spi_mode0.defect.vcd"): "00",
            ("spi=miso-data:warnings", "spi_mode0.defect.vcd"): "9A",
        }
        calls = []

        def run(argv, timeout):
            key = (argv[-1], Path(argv[argv.index("-i") + 1]).name)
            calls.append(key)
            return SimpleNamespace(returncode=0, stderr="", stdout=annotations("spi", responses[key]))

        with TemporaryDirectory() as temp, patch("sigrok_check.command", side_effect=run):
            build = Path(temp)
            self.assertEqual(check_case(case, trace, build, "sigrok-cli")["errors"], [])
            self.assertEqual(set(calls), responses.keys())
            self.assertEqual(len(calls), 4)
            self.assertTrue((build / "spi_mode0.mosi-data.stdout.txt").is_file())
            self.assertTrue((build / "spi_mode0.miso-data.stdout.txt").is_file())
            for selection, name in tuple(responses):
                if name == "spi_mode0.defect.vcd":
                    responses[selection, name] = responses[selection, "spi_mode0.vcd"]
            with redirect_stderr(StringIO()):
                errors = check_case(case, trace, build, "sigrok-cli")["errors"]
            self.assertIn("defect: decoder still accepted the expected payload", errors)

        self.assertTrue(discrepancies(case, annotations("spi", "9A"), 0))
        self.assertTrue(discrepancies(case, annotations("spi", "A6"), 1))
        self.assertTrue(discrepancies(case, annotations("spi", "A6", "CS deasserted"), 0))

    def test_jtag_compares_each_scan_direction_and_width(self):
        case = select_cases("jtag")[0]
        good = annotations(
            "jtag",
            "DR TDI: 00000000000000000000000000000000 (0x0), 32 bits",
            "DR TDO: 00010010001101000101011001111001 (0x12345679), 32 bits",
            "IR TDI: 0010 (0x2), 4 bits",
            "IR TDO: 0101 (0x5), 4 bits",
            "DR TDI: 10100101 (0xa5), 8 bits",
            "DR TDO: 00111100 (0x3c), 8 bits",
        )
        self.assertEqual(discrepancies(case, good), [])
        for wrong in (good.replace("IR TDI", "IR TDO"), good.replace("4 bits", "5 bits"),
                      good.replace("00111100", "00111101")):
            self.assertTrue(discrepancies(case, wrong))

    def test_wiegand_rejects_either_bad_parity_bit_and_missing_final_bit(self):
        case = select_cases("wiegand")[0]
        bits = "00001001000110100010101100"
        good = annotations("wiegand", *bits, f"26 bits {bits}")
        self.assertEqual(discrepancies(case, good), [])
        for wrong in ("1" + bits[1:], bits[:-1] + "1", bits[:-1]):
            self.assertTrue(discrepancies(case, annotations("wiegand", *wrong, f"{len(wrong)} bits {wrong}")))

    def test_onewire_checks_reset_presence_bits_and_unlabelled_diagnostics(self):
        case = select_cases("onewire")[0]
        bits = "1100110000010100"
        good = annotations("onewire_link", "Reset", "Presence: true", *(f"Bit: {bit}" for bit in bits))
        self.assertEqual(discrepancies(case, good), [])
        for wrong in (good.replace("Presence: true", "Presence: false"),
                      good.rsplit("\n", 1)[0],
                      good + "\nonewire_link-1: Time slot not long enough"):
            self.assertTrue(discrepancies(case, wrong))

    def test_modbus_rejects_bad_crc_or_uart_parity(self):
        case = select_cases("modbus")[0]
        good = annotations("modbus", "Slave ID: 17", "Function 3: Read Holding Registers",
                           "Start at address 0x6B / 30108", "Read 3 units of data", "CRC correct")
        self.assertEqual(discrepancies(case, good), [])
        self.assertTrue(discrepancies(case, good.replace("CRC correct", "CRC should be 1 2")))
        self.assertTrue(discrepancies(case, good + "\nuart-1: 0"))


    def test_dmx_rejects_wrong_missing_or_error_text(self):
        case = select_cases("dmx512")[0]
        good = annotations("dmx512", "0 / 0x0", "150 / 0x96", "105 / 0x69")
        self.assertEqual(discrepancies(case, good), [])
        for wrong in (good.replace("150 / 0x96", "151 / 0x97"), good.rsplit("\n", 1)[0],
                      good + "\ndmx512-1: Error"):
            self.assertTrue(discrepancies(case, wrong))

    def test_ps2_next_start_only_extends_an_idle_capture(self):
        case = select_cases("ps2_host_rx")[0]
        trace = Trace(((0, 3), (20_000, 2), (40_000, 3)), 50_000)
        extended = append_ps2_start(case, trace)
        self.assertEqual(extended.rows[:-1], trace.rows)
        self.assertEqual(extended.rows[-1], (50_050_000, 0))
        with self.assertRaises(ValueError):
            append_ps2_start(case, Trace(((0, 3), (20_000, 2)), 50_000))


if __name__ == "__main__":
    unittest.main()
