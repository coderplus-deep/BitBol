# BitBol

A voice-first guide that tells small food businesses which FSSAI route applies:
Basic Registration, State Licence, Central Licence or Unresolved.

**AI understands and explains. Rules decide.**

## How the parts fit

1. AI listens and pulls out the facts: kind of business, yearly turnover, online selling, and so on.
2. BitBol reads the facts back. The owner confirms them.
3. The rulebook decides the route. The same facts always give the same answer.
4. The answer lists the official passages behind it in `send_to_rag`. RAG fetches those, and AI explains them in simple words.

If something is missing or unclear, the answer is Unresolved, with the question to ask next.
BitBol never submits anything and never claims approval.

## What is here

| File | What it holds |
| --- | --- |
| `rulebook/rules.yaml` | The rules, limits, sources, questions and document lists. Edit this, not the code. |
| `bitbol/engine.py` | Reads the rulebook and works out the route. |
| `tests/cases.yaml` | Example businesses and the answer each should get, including the 8 pilot interviews. |

## Try it

```
pip install -r requirements.txt
python -m pytest
```

```python
from bitbol import decide

decide({
    "kinds": ["general_manufacturing"],       # a home baker
    "turnover": {"min": 4000000},             # Rs 40 lakh last year
    "online": ["none"], "events": "serves_guests", "states": 1, "place": "normal",
    "current": "basic",
})["route_name"]                              # 'State Licence', because catering was added
```

## Changing a rule

- Each rule has a `status`: `official`, `our_reading` or `team_choice`.
- Points where FSSAI is silent or its papers differ are under `team_choices`. Change the word there and the answers change.
- Every rule needs a `cite`. Run the tests after any edit.
- Rules were checked against the official documents on 1 January 2027.
