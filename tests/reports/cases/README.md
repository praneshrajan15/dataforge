# Public edition sources

These reduced CSVs are constructed examples. They describe a subscriber's
selected rows, never the publishers' infrastructure. The native procedure
receives source observations and the old CSV. The revised CSV is reserved for
the independent reader.

The two transitions in `weekly/history.json` are synthetic training examples
for optional rule discovery. They have their own stated basis and dates.
The discovery input excludes the target's revised edition and contract.

* US Department of Labor, seasonally adjusted initial claims, page 4 of
  [September 17](https://www.dol.gov/sites/dolgov/files/OPA/newsreleases/ui-claims/20261529.pdf#page=4)
  and [September 24](https://www.dol.gov/sites/dolgov/files/OPA/newsreleases/ui-claims/20261535.pdf#page=4),
  2026. Retain the two common weeks, both rolling averages, and the unadjusted
  series as a separate measure. Apply the sum of the four weekly changes to
  each four-week total. Earlier zero changes are a fixture assumption consistent
  with the published aggregates.
* Wikimedia Foundation Governance Wiki, EU project family table, revisions
  [552123](https://foundation.wikimedia.org/w/index.php?oldid=552123) and
  [552124](https://foundation.wikimedia.org/w/index.php?oldid=552124), 13 February
  2026. Adapted numerical observations from Wikimedia contributors under
  [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
  Use the issuer's [February export](https://gitlab.wikimedia.org/mayakpwiki/unique-devices-data/-/tree/6029ab27a81b0ff97e2d8fb262a72157f19b17c1)
  to recompute the historical Wikipedia estimate. Other periods are controls.
  Wikispecies' unusual value is transcribed as issued. Dates identify the
  opening month of each interval.
