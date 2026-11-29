"""What Opentrons' simulator refuses on its own, and what it lets through.

Each test tries one mistake on a fresh deck at the API level in ``deck.py``.
A test named ``refuses`` records the error the simulator raises.
A test named ``allows`` records a mistake that passes silently, which the server must track
and refuse itself if it is to be refused at all.
If an Opentrons upgrade changes any of these, the test fails and says which.
"""

import opentrons.protocol_api.labware
import opentrons.protocol_engine.errors
import pytest

import liquid_handler_mcp.deck


@pytest.fixture
def deck() -> liquid_handler_mcp.deck.Deck:
    """A fresh deck. Each one leaks a simulator thread until the test process exits."""
    return liquid_handler_mcp.deck.build_deck()


# The obvious mistakes.


def test_simulator_refuses_aspirating_without_a_tip(deck: liquid_handler_mcp.deck.Deck) -> None:
    with pytest.raises(
        opentrons.protocol_engine.errors.ProtocolCommandFailedError, match="TipNotAttachedError"
    ):
        deck.pipette.aspirate(100, deck.labware["reservoir"]["A1"])


def test_simulator_allows_aspirating_below_the_pipette_minimum(
    deck: liquid_handler_mcp.deck.Deck,
) -> None:
    deck.pipette.pick_up_tip()

    deck.pipette.aspirate(10, deck.labware["reservoir"]["A1"])

    assert deck.pipette.min_volume == 20
    assert deck.pipette.current_volume == 10


def test_simulator_allows_dispensing_below_the_pipette_minimum(
    deck: liquid_handler_mcp.deck.Deck,
) -> None:
    deck.pipette.pick_up_tip()
    deck.pipette.aspirate(100, deck.labware["reservoir"]["A1"])

    deck.pipette.dispense(5, deck.labware["plate"]["A1"])

    assert deck.pipette.current_volume == 95


def test_simulator_refuses_aspirating_above_the_pipette_maximum(
    deck: liquid_handler_mcp.deck.Deck,
) -> None:
    deck.pipette.pick_up_tip()

    with pytest.raises(
        opentrons.protocol_engine.errors.ProtocolCommandFailedError,
        match="InvalidAspirateVolumeError",
    ):
        deck.pipette.aspirate(400, deck.labware["reservoir"]["A1"])


def test_simulator_refuses_aspirating_past_the_maximum_in_two_steps(
    deck: liquid_handler_mcp.deck.Deck,
) -> None:
    deck.pipette.pick_up_tip()
    deck.pipette.aspirate(200, deck.labware["reservoir"]["A1"])

    with pytest.raises(
        opentrons.protocol_engine.errors.ProtocolCommandFailedError,
        match="only 100.0 is available in the tip",
    ):
        deck.pipette.aspirate(200, deck.labware["reservoir"]["A1"])


def test_simulator_refuses_a_tip_when_the_rack_is_empty(
    deck: liquid_handler_mcp.deck.Deck,
) -> None:
    for _ in range(96):
        deck.pipette.pick_up_tip()
        deck.pipette.drop_tip()

    # The error carries no message, so the agent would need one written for it.
    # pipette.reset_tipracks() refills the rack without a new simulator.
    with pytest.raises(opentrons.protocol_api.labware.OutOfTipsError, match="^$"):
        deck.pipette.pick_up_tip()


def test_simulator_allows_picking_up_a_used_tip_by_its_well(
    deck: liquid_handler_mcp.deck.Deck,
) -> None:
    """The rack runs out only when the simulator chooses the tip, not when the caller does."""
    deck.pipette.pick_up_tip(deck.labware["tip_rack"]["A1"])
    deck.pipette.drop_tip()

    deck.pipette.pick_up_tip(deck.labware["tip_rack"]["A1"])

    assert deck.pipette.has_tip


@pytest.mark.parametrize("well_name", ["I1", "A13", "a1"])
def test_simulator_refuses_a_well_that_does_not_exist(
    deck: liquid_handler_mcp.deck.Deck, well_name: str
) -> None:
    # A plain dictionary lookup: the message is the well name and nothing else.
    with pytest.raises(KeyError, match=well_name):
        deck.labware["plate"][well_name]


# No API level makes the simulator refuse on liquid, so the server must track well volumes.
# From 2.21 a well given liquid with load_liquid tracks its volume, but aspirating past empty
# takes it negative, and a well with nothing loaded does not track what is dispensed into it.
# Checked at 2.21, 2.22, 2.24, 2.26 and 2.28.


def test_simulator_allows_dispensing_more_than_a_well_holds(
    deck: liquid_handler_mcp.deck.Deck,
) -> None:
    well = deck.labware["plate"]["A1"]
    deck.pipette.pick_up_tip()

    for _ in range(3):
        deck.pipette.aspirate(300, deck.labware["reservoir"]["A1"])
        deck.pipette.dispense(300, well)

    assert well.max_volume == 360


def test_simulator_allows_aspirating_from_an_empty_well(
    deck: liquid_handler_mcp.deck.Deck,
) -> None:
    deck.pipette.pick_up_tip()

    deck.pipette.aspirate(100, deck.labware["plate"]["A1"])

    assert deck.pipette.current_volume == 100


# Further mistakes the action tools will meet.


def test_simulator_refuses_a_second_tip(deck: liquid_handler_mcp.deck.Deck) -> None:
    deck.pipette.pick_up_tip()

    with pytest.raises(
        opentrons.protocol_engine.errors.ProtocolCommandFailedError, match="TipAttachedError"
    ):
        deck.pipette.pick_up_tip()


def test_simulator_refuses_dropping_a_tip_it_does_not_have(
    deck: liquid_handler_mcp.deck.Deck,
) -> None:
    with pytest.raises(
        opentrons.protocol_engine.errors.ProtocolCommandFailedError, match="TipNotAttachedError"
    ):
        deck.pipette.drop_tip()


def test_simulator_refuses_dispensing_more_than_the_tip_holds(
    deck: liquid_handler_mcp.deck.Deck,
) -> None:
    deck.pipette.pick_up_tip()
    deck.pipette.aspirate(50, deck.labware["reservoir"]["A1"])

    with pytest.raises(
        opentrons.protocol_engine.errors.ProtocolCommandFailedError,
        match="InvalidDispenseVolumeError",
    ):
        deck.pipette.dispense(100, deck.labware["plate"]["A1"])


def test_simulator_refuses_aspirating_from_a_tip_rack(
    deck: liquid_handler_mcp.deck.Deck,
) -> None:
    deck.pipette.pick_up_tip()

    with pytest.raises(ValueError, match="Cannot aspirate/dispense to a tip rack"):
        deck.pipette.aspirate(50, deck.labware["tip_rack"]["B1"])


def test_deck_keeps_working_after_a_refusal(deck: liquid_handler_mcp.deck.Deck) -> None:
    """The server reuses one deck, so a refusal must not leave it unusable."""
    with pytest.raises(opentrons.protocol_engine.errors.ProtocolCommandFailedError):
        deck.pipette.aspirate(100, deck.labware["reservoir"]["A1"])

    deck.pipette.pick_up_tip()
    deck.pipette.aspirate(100, deck.labware["reservoir"]["A1"])
    deck.pipette.dispense(100, deck.labware["plate"]["A1"])
    deck.pipette.drop_tip()

    assert not deck.pipette.has_tip
    assert deck.pipette.current_volume == 0
