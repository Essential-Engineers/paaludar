"""The simulated payer and account checks. No database."""

from paaludar.payers import Destination, SimulatedPayer, problem


def test_destinations_are_masked():
    assert Destination("upi", upi_id="savitha.k@okaxis").masked == "sa***@okaxis"
    assert Destination("bank", account="026291800001191", ifsc="YESB0000262").masked == "XXXX1191 YESB0000262"


def test_account_format_checks():
    assert problem(Destination("upi", upi_id="no-handle")) == "invalid UPI ID"
    assert problem(Destination("bank", account="12ab", ifsc="SBIN0008752")) == "invalid account number"
    assert problem(Destination("bank", account="000100289877623", ifsc="SBIN8752")) == "invalid IFSC code"
    assert problem(Destination("bank", account="000100289877623", ifsc="SBIN0008752")) is None


def test_simulated_outcomes_depend_only_on_destination_and_key():
    payer = SimulatedPayer()
    ok = payer.send("k1", 4_598_81, Destination("upi", upi_id="sim01@testupi"))
    assert ok.status == "processed" and ok == payer.send("k1", 4_598_81, Destination("upi", upi_id="sim01@testupi"))
    assert payer.send("k2", 100, Destination("upi", upi_id="failure01@testupi")).status == "failed"
    assert payer.send("k3", 100, Destination("bank", account="910000000000", ifsc="SIMB0000001")).reason == "account closed"
    assert payer.send("k4", 0, Destination("upi", upi_id="sim01@testupi")).status == "failed"
