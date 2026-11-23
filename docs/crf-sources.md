# Concentration-response functions: sources, parameters, verification status (NW-44)

Implemented in `project/src/crf.py`; tests in `project/tests/test_crf.py`.
Not recorded as an ADR (agents may not create ADRs). Modelling choices below
are flagged **[CHOICE]** for the owner to accept or change.

## ADR 0006 (no double health-weighting)

The CRFs are applied only in `crf.py`, to concentration *changes*. The adjoint
cost function has not been confirmed (NW-41). `structure_mortality()` takes
`sensitivity_is_health_weighted=True` and refuses (`ValueError`, cites ADR 0006)
so that a health-weighted upstream cannot be silently multiplied by a CRF again.
Exposure inputs from NW-43 must be raw concentration changes (ppb O3, ug/m3 PM2.5).

## Ozone: Turner et al. 2016

Turner MC, Jerrett M, Pope CA III, et al. *Long-term ozone exposure and mortality
in a large prospective study.* Am J Respir Crit Care Med 2016;193(10):1134-1142.
doi:10.1164/rccm.201508-1633OC; open full text PMC4872664 (read at
https://pmc.ncbi.nlm.nih.gov/articles/PMC4872664/ on 2026-11-23).

| Quantity | Value | Where in paper | Status |
|---|---|---|---|
| Respiratory mortality HR per 10 ppb, multipollutant (PM2.5-adjusted) | 1.12 (1.08-1.16) | Table 2, "Diseases of the respiratory system" (20,484 deaths); abstract | verified, used (central) |
| Same, per 7.1 ppb (5th percentile-to-mean increment) | 1.08 (1.05-1.11) | Table 3 | verified, used as worked-value test |
| Single-pollutant respiratory HR per 10 ppb | 1.14 (1.10-1.18) | Results text (Table E6) | verified; `TURNER_2016_RESP_SINGLE_POLLUTANT`, not default |
| Exposure metric | annual (year-round) mean of daily 8-h max (MDA8) O3, HBM model, 2002-2004 | Methods | verified |
| Summer (Apr-Sep) metric | respiratory HR "attenuated" (Table E9) | Results text | **numbers unverified** (online supplement not accessible); not implemented |
| Threshold at 35 ppb | HR 1.17 (1.11-1.22) per 10 ppb above 35 ppb, year-round O3 only, P=0.002 | Results text | verified; **not used** |
| HR by age/PM-model alternatives (Tables E7, E11, E12) | - | online supplement | unverified; not used |

**[CHOICE]** Default = the two-pollutant 1.12 (the paper's headline respiratory
result; a 2-pollutant model avoids attributing PM-related mortality to ozone,
which matters because PM2.5 is also counted via GEMM). Log-linear, no threshold
(the more conservative reading; the threshold is suggestive and only for the
year-round metric). Uncertainty = published 95% CI on the log scale.

**Metric mismatch to resolve downstream (not in this task):** the HR is per ppb of
*annual-mean MDA8* O3. Adjoint ozone sensitivities (NW-41/NW-43) must be
converted to an annual-mean MDA8 change; a 24-h or seasonal mean change is a
different metric and would be a mis-application. CPS-II cohort mean 38.2 ppb
(range 26.7-59.3), so changes are small relative to the cohort range.

Test of the worked value: Table 2 (1.12 per 10 ppb) rescaled to 7.1 ppb gives
1.084 (low 1.056, high 1.111); Table 3 publishes 1.08 (1.05-1.11). Both inputs
are rounded to 2 dp, tolerance +-0.01 plus propagated rounding.

## PM2.5: GEMM (Burnett et al. 2018)

Burnett R, Chen H, Szyszkowicz M, et al. *Global estimates of mortality associated
with long-term exposure to outdoor fine particulate matter.* PNAS
2018;115(38):9592-9597. doi:10.1073/pnas.1803222115; PMC6156628 (main text via
Europe PMC REST full text; SI Appendix `pnas.1803222115.sapp.pdf`, sha256
`426b72754bc5939d4ccb83064f1d8feecb54471c6d7df9a911b0e73b17f1bf3c`, from
`https://www.ebi.ac.uk/europepmc/webservices/rest/PMC6156628/supplementaryFiles`).

Function (SI Table S2 footnote): `GEMM(z) = exp{theta*log(z/alpha+1)/(1+exp(-(z-mu)/nu))}`,
`z = max(0, PM2.5 - 2.4 ug/m3)`; natural log. Counterfactual 2.4 ug/m3 = lowest
exposure in any of the 41 cohorts (main text). PAF = 1 - 1/RR (SI).

Parameters used by default (**verified**, SI Table S2, NCD+LRI, age >25, with the
Chinese male cohort): theta = 0.1430, SE(theta) = 0.01807, alpha = 1.6,
mu = 15.5, nu = 36.8. The whole table (NCD+LRI, IHD, stroke by 5-yr age bin;
COPD, lung cancer, LRI; with and without the Chinese male cohort) is in
`project/data/crf/gemm_table_s2.csv`, transcribed from the extracted PDF text.
Spot-checked rows are asserted in the tests against hand-typed values; the other
rows have **not been independently re-keyed** (single transcription).
The default parameter set agrees with an independent paper that quotes it
(PMC8421321: theta 0.1430, alpha 1.6, mu 15.5, "gamma" 36.8, cf 2.4).

Uncertainty: the paper attributes all ensemble uncertainty to theta
(Methods: "We attribute all of the uncertainty ... to theta"), so bounds are
theta +- 1.96 SE(theta) with alpha, mu, nu fixed. **[CHOICE]** The 1.96 normal
multiplier is ours; the published CI (e.g. global 7.5-10.3 M deaths) comes from
bootstrap, not from this approximation. Not included: baseline-rate, exposure
and population uncertainty; the choice with/without the Chinese cohort (use
`with_china_cohort=False` for a sensitivity run).

**[CHOICE]** All-adult NCD+LRI (`>25`) row, not the age-specific rows, because the
open baseline source gives age-adjusted/all-age rates (see below). Age-specific
use needs age-specific rates *and* population.

**Worked-value limit (honest):** the paper does not tabulate a RR at a stated
concentration in accessible text; the main-text Fig. 1 is a graph. The GEMM tests
therefore use hand arithmetic from the SI formula (e.g. RR(12.4)=1.1401,
RR(35)=1.3086) and the SI-row transcription, not a published RR value.
A cross-check against main-text Table 1 (country totals) was attempted and is
**not** a valid test: Table 1 uses gridded exposure, country baseline rates and
age-specific theta. Using only the population-weighted mean PM2.5 the 20%/100%
excess-death ratio comes out 0.18 (Canada/USA, 7.9 ug/m3) vs 0.197 published, and
0.126 vs 0.162 globally, as expected from the nonlinearity and exposure
heterogeneity. This is documented, not asserted.

## Baseline mortality (open source) and how to fetch it

Needed: annual per-person death rate for (a) respiratory causes (ICD-10 J00-J98,
ozone CRF) and (b) NCD+LRI, adults 25+ (GEMM), per grid cell/county.
`crf.py` takes per-person rates (`per_100k_to_rate()` converts, and rejects
rates >1, the usual per-100,000 mistake).

1. **Chosen / verified reachable: NCHS "Leading Causes of Death: United States"**,
   CDC open data (US Government Work, public domain), Socrata dataset `bi63-dtpu`,
   1999-2017, by state, deaths and age-adjusted death rate (AADR, per 100,000,
   2000 US standard population). Fetch:
   `curl 'https://data.cdc.gov/resource/bi63-dtpu.json?$where=state='"'"'United%20States'"'"'%20AND%20(cause_name='"'"'CLRD'"'"'%20OR%20cause_name='"'"'All%20causes'"'"')%20AND%20year>='"'"'2014'"'"'&$order=year,cause_name'`
   Snapshot saved: `project/data/crf/nchs_leading_causes_us_2014_2017.json`
   (sha256 `ae7c6924e2e96d54224c3fd4ca62b2b00f4b2a05fd9146190bfe14ad9eb690b2`,
   fetched 2026-11-23); 2017 CLRD: 160,201 deaths, AADR 40.9. **Limits:** state
   not county; stops at 2017; CLRD (J40-J47) is narrower than "respiratory
   J00-J98"; no NCD+LRI; age-adjusted not crude. Fine for a first national
   pass; the model needs a proper crude, adult, cause-matched rate.
2. **Target for the real run: CDC WONDER, Underlying Cause of Death 1999-2020
   (D76) or 2018-2023 (D158)**, county, ICD-10 J00-J98 (and all-cause minus
   external causes V01-Y89 for NCD+LRI), ages 25+, single year matching the 2019
   run. Public, no login; the web form requires accepting the data-use
   agreement; county counts of 1-9 are suppressed and rates with <20 deaths are
   flagged "Unreliable". Fetch: web form (`https://wonder.cdc.gov/ucd-icd10.html`)
   with "Group By: County", or the XML API (POST to
   `https://wonder.cdc.gov/controller/datarequest/D76`, see
   https://wonder.cdc.gov/wonder/help/WONDER-API.html). **Not verified here:**
   from this sandbox the form page returned HTTP 403 and API requests returned
   500/429, so no county data were downloaded and the exact request XML is untested.
   Population denominators: CDC WONDER gives them with the rates; the project
   exposure population grid (NW-43, WorldPop 2019) must be reconciled with
   county-level age structure.
3. **Alternative: IHME GBD Results Tool** (`https://vizhub.healthdata.org/gbd-results/`),
   country/state by cause and age, free non-commercial use but requires a (free)
   IHME login; GBD US county estimates are in GHDx record "United States Causes
   of Death by County 1980-2014" (link not verified). Not tested.

Time-matching: baseline rates (2017 snapshot or 2019 WONDER) are held fixed;
the CRFs are applied to the *difference* between network structures, so rate
uncertainty is common to both and largely cancels in the comparison but not in
absolute deaths.

## Population-weighted sum check

`population_weighted_sum_check()` verifies that cell-by-cell central burden equals
the independently computed aggregate  sum_i y0_i * P_i * (d ln RR/dC)_i / RR_i * dC_i
(ozone: beta * y0 * population-integrated exposure) for small increments. It is
tested on synthetic cells only; running it on real per-structure fields requires
NW-43 output.
