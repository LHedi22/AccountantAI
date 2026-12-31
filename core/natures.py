"""What an expense is, and the account that follows. The LLM may only choose a nature. This table chooses the account.

The account codes must be confirmed by an accountant.
"""
from __future__ import annotations

from dataclasses import dataclass

NOT_SURE = "not_sure"
# nature: (account, what it covers)
NATURES = {
    "goods": ("607", "finished products bought to be sold again as they are"),
    "raw_materials": ("601", "ingredients or materials that the company turns into what it sells, such as coffee, sugar or flour"),
    "office_supplies": ("606", "items used up by office work: paper, pens, folders, ink"),
    "energy": ("606", "electricity, gas, water or fuel"),
    "maintenance": ("615", "upkeep, servicing or repair of equipment, vehicles or premises, including parts used for a repair"),
    "rent": ("613", "rent of premises or equipment"),
    "professional_fees": ("622", "fees of a lawyer, accountant, notary, architect or consultant"),
    "advertising": ("623", "advertising, posters, brochures or promotion"),
    "transport": ("624", "freight: goods carried by truck, ship or plane, with loading and unloading"),
    "travel": ("625", "travel, hotel nights or meals during a business trip"),
    "postal": ("626", "letters and parcels sent by post or courier, telephone or internet"),
}


@dataclass(frozen=True)
class Meaning:
    """The nature of each line, with the words it relies on. No lines: the answer is "not sure"."""
    lines: tuple[tuple[str, str], ...] = ()
    available: bool = True      # False: the interpreter is not set up or did not answer


def account_for(meaning: Meaning, used: set[str]) -> tuple[str, str] | None:
    """The one account that every line points to, only if this company already used it for this supplier."""
    accounts = {NATURES[nature][0] if nature in NATURES else None for nature, _ in meaning.lines}
    if len(accounts) != 1 or not accounts <= used:
        return None
    return accounts.pop(), meaning.lines[0][1]
