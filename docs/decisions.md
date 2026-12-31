# Why it is built this way

| Choice | Instead of | Why | What it costs |
|---|---|---|---|
| Forecast the total for the next 14 days | Forecast each day, then add up | A buyer asks "will this last until the next delivery?". Adding up daily 90% levels overshoots, because good and bad days partly cancel | No day-by-day picture |
| Order to a high level (P90) | Order to the average | Ordering the average runs out about half the time | More stock on the shelf |
| Read the levels straight from past 14-day totals | A machine learning model | It can be explained in one sentence and gives a baseline that a model has to beat | It cannot see a promotion or a holiday coming |
| Replay past weeks using only earlier data | One accuracy score | A buyer cares about empty shelves, not about average error. Using only earlier data stops the replay from cheating | Slower, and it assumes recorded sales were the full demand |
| Refuse a file with a gap in the dates | Fill the gap with zeros | A missing day would look like a day with no customers | Someone has to find the missing file |
| DuckDB, one file | PostgreSQL | One analyst, small data, no server to look after | One writer at a time |

## The hard question: did it win only by holding more stock?

Partly, and it should be said out loud. The forecast rule held 78% more stock. The usual rule has no safety stock at all,
so this is not yet a fair fight. The next test is to give the usual rule the same amount of stock and compare again.

The P90 level covered demand 83% of the time in the replay, not the 90% it aimed for. The method looks back half a year
and reacts slowly when demand grows. That is the first thing a better model would have to fix.
