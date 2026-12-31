"""Place names used to notice when a model mentions somewhere the buyer did not."""

import re
from typing import get_args

from app.schemas import State

STATES = {state.casefold() for state in get_args(State)}
STATE_ALIASES = {
    "orissa": "odisha",
    "pondicherry": "puducherry",
    "uttaranchal": "uttarakhand",
    "new delhi": "delhi",
    "delhi ncr": "delhi",
    "jammu & kashmir": "jammu and kashmir",
    "andaman & nicobar islands": "andaman and nicobar islands",
    "andaman and nicobar": "andaman and nicobar islands",
    "dadra and nagar haveli": "dadra and nagar haveli and daman and diu",
    "dadra & nagar haveli": "dadra and nagar haveli and daman and diu",
    "daman and diu": "dadra and nagar haveli and daman and diu",
    "daman & diu": "dadra and nagar haveli and daman and diu",
}
CITIES = set(
    """agra ahmedabad ajmer aligarh allahabad amritsar anand ankleshwar aurangabad bangalore
    bareilly baroda belgaum bengaluru bharuch bhavnagar bhilai bhiwandi bhopal bhubaneswar bikaner
    calicut chennai cochin coimbatore cuttack dehradun dhanbad durgapur erode faridabad gandhidham
    gandhinagar ghaziabad goa gorakhpur gurgaon gurugram guntur guwahati gwalior hosur howrah hubli
    hyderabad indore jabalpur jaipur jalandhar jalgaon jammu jamnagar jamshedpur jodhpur kanpur
    karnal kochi kolhapur kolkata kota kozhikode lucknow ludhiana madurai mangalore mathura meerut
    mehsana moradabad morbi mumbai mysore mysuru nagpur nashik noida panipat patna prayagraj pune
    raipur rajahmundry rajkot ranchi rourkela salem sangli siliguri solapur srinagar surat thane
    thrissur tiruchirappalli tirupati tiruppur trivandrum udaipur vadodara valsad vapi varanasi
    vijayawada visakhapatnam warangal delhi""".split()
)
_PLACES = re.compile(
    r"\b(" + "|".join(sorted(map(re.escape, CITIES | STATES), key=len, reverse=True)) + r")\b"
)


def normal_state(name: str | None) -> str | None:
    """None if this is not a state we know, so an odd spelling never lowers a score."""
    key = " ".join((name or "").casefold().split())
    key = STATE_ALIASES.get(key, key)
    return key if key in STATES else None


def places_in(text: str) -> set[str]:
    return set(_PLACES.findall(text.casefold()))
