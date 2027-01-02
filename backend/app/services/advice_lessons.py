"""What two halves of sixteen past years say, as the AI models read it (see
advice.py). Results of our own tests, without the names of companies or years.
Written by a script: not to be changed by hand.
"""

LESSONS = {
    "one": """TABLE 1. THE FIGURES
name | the fifth with the most of it, chosen anew every month: gain less the average of its index, in each of the eight years (A1 A2 B1 B2 C1 C2 D1 D2) | mean of the eight | mean of the fifth with the least of it | of 100 companies that lost 20% or more within a year, from the fifth with the least to the fifth with the most | average place (0 to 100) at the beginning of a pair of the tenth that then rose most, and of the tenth that fell most | list of 20 by the most of it, and by the least of it: gain a year less the S&P 500 | the same with the grade: score = grade + figure, and grade + (1 - figure)
grade | +3 0 +1 +4 -2 +1 +9 +3 | +2.3 | -2.9 | 21 18 18 14 16 | 55 45 | -1.9 -10.9 | - -
today | +5 +3 +5 -6 +1 -1 +7 +9 | +2.9 | -1.8 | 20 16 18 17 17 | 56 48 | -1.5 - | - -
cash_profit | +4 -2 +4 -3 +2 +7 +12 +3 | +3.4 | -0.7 | 25 17 20 18 14 | 61 53 | +1.2 -5.1 | -1.3 -9.4
profit_assets | +6 -2 +3 -7 +2 +4 +13 +3 | +2.9 | +0.6 | 24 16 18 15 14 | 55 48 | -0.1 -7.2 | -1.5 -7.9
profit_equity | +5 +1 +1 -7 +2 +3 +6 +7 | +2.3 | -0.7 | 23 18 16 14 15 | 54 44 | -3.9 -10.7 | +1.4 -6.0
gross_profit | +5 +1 -3 -7 -1 +9 +9 +2 | +1.9 | -2.3 | 22 16 16 14 19 | 57 45 | -2.3 -13.0 | -0.4 -7.5
net_margin | 0 -5 +3 -3 +1 -10 -2 +6 | -1.4 | +0.6 | 25 18 14 15 17 | 51 44 | -7.4 -9.5 | -3.1 -7.7
sales_assets | +4 -1 0 -4 -1 +8 +8 0 | +1.6 | -8.5 | 23 19 19 17 17 | 57 54 | -5.8 -6.4 | -4.6 -6.2
paper_profit | +3 -1 -2 -11 +3 +2 -1 +2 | -0.5 | +0.4 | 24 17 16 14 18 | 45 41 | -6.4 -10.8 | -3.3 -2.6
growth | -3 -2 +5 -11 +1 -2 +3 +7 | -0.3 | -0.3 | 20 16 13 15 23 | 53 56 | -11.7 -7.4 | -0.8 -3.0
growth_before | -9 -4 -6 -9 +3 +3 +5 +8 | -1.1 | -1.9 | 18 14 13 15 22 | 54 38 | -11.5 -7.0 | -4.6 -6.2
growth_low | -2 -3 +4 -12 -1 +2 +4 +8 | +0.2 | -0.9 | 20 16 14 15 22 | 53 52 | -4.3 -6.2 | -2.6 -6.2
profit_up | - +2 +2 -8 - -6 +3 +3 | -0.6 | -0.0 | 9 7 5 5 8 | 56 47 | -7.4 -4.7 | -4.1 -6.2
cash_profit_up | - +4 0 -3 - -4 +2 +1 | +0.1 | +1.4 | 9 7 7 6 8 | 53 45 | -5.5 -7.2 | -1.8 -6.6
margin_up | - +3 +4 -6 - -11 -1 +4 | -1.0 | -0.2 | 9 7 6 5 6 | 56 46 | -9.2 -11.1 | -4.2 -7.9
asset_growth | -9 -5 +5 -9 +5 +11 +4 +1 | +0.4 | -0.6 | 19 15 14 16 20 | 54 58 | -5.9 -5.3 | +1.2 -3.6
research | -6 -1 +5 0 +6 +7 +3 -5 | +1.0 | - | - | 55 50 | -1.7 -7.4 | -1.3 -6.8
profit_price | +3 +1 -2 +5 -6 -5 +3 +2 | +0.2 | +1.1 | 24 13 12 15 22 | 46 48 | -12.2 -10.7 | -7.1 -5.9
cash_price | 0 -2 -8 +8 -5 +11 +9 -6 | +0.9 | -2.3 | 26 14 12 15 24 | 49 46 | -12.1 -9.0 | -9.6 -2.4
operating_price | +5 -5 -10 +7 -8 +1 +8 -4 | -1.0 | +1.3 | 19 12 13 19 28 | 42 53 | -11.0 -1.1 | -11.0 +1.8
sales_price | -5 +1 -6 +9 -5 +18 +7 -3 | +2.1 | -0.9 | 15 15 16 17 24 | 45 53 | -9.5 -5.2 | -6.8 +1.5
book_price | -4 +2 -8 +17 -6 +3 +2 -1 | +0.6 | +3.0 | 16 13 17 19 23 | 42 52 | -7.5 -6.0 | -7.7 -4.8
payout | +7 +2 -3 +6 -3 +4 +4 -2 | +2.0 | +0.1 | 22 19 13 14 19 | 43 43 | -5.7 -0.7 | -5.8 -4.1
dividend | +8 -1 -4 +5 -3 +5 -5 +1 | +0.7 | +0.3 | 20 17 14 14 17 | 42 46 | -11.4 +1.8 | -6.3 -3.5
share_growth | -7 -2 +2 -5 -3 0 -4 +4 | -1.9 | +1.1 | 17 15 16 19 20 | 48 55 | -11.1 -2.7 | -3.1 -3.9
debt | +8 -3 -8 +1 +3 +7 -6 0 | -0.0 | +3.8 | 18 20 17 17 18 | 48 52 | -6.0 -2.5 | -5.3 -4.1
rise_12 | -3 +1 +8 -12 -1 -2 -1 +14 | +0.4 | -0.6 | 28 17 14 13 15 | 51 42 | +1.9 -10.6 | +0.9 -1.3
rise_6 | -3 -7 +5 -1 -3 -7 0 +3 | -1.7 | +0.8 | 26 17 15 13 16 | 52 46 | -0.6 -12.9 | -0.9 -2.7
rise_1 | -4 -9 -2 -8 -5 +14 -5 -4 | -2.8 | +2.2 | 23 16 15 15 19 | 43 47 | -10.5 -3.6 | -5.1 -3.5
rise_week | -5 0 -3 -3 -3 +10 +3 -6 | -0.9 | +0.6 | 21 16 15 16 21 | 46 55 | -12.1 -5.8 | -7.5 -3.2
near_high | +3 -5 +9 -8 -4 -11 -8 +1 | -2.9 | +0.9 | 31 18 15 12 11 | 45 38 | -7.5 -11.4 | -2.1 -4.1
above_200 | -2 -5 +5 -9 -4 -5 -6 +6 | -2.3 | +2.7 | 28 17 15 13 15 | 48 44 | -4.4 -4.3 | -1.7 -2.8
swing | -13 -1 -16 +11 -5 +33 +9 -1 | +2.1 | -3.0 | 8 10 16 21 33 | 60 72 | -11.7 -6.5 | -9.9 -3.4
own_swing | -10 -4 -14 +9 -2 +24 +3 -4 | +0.4 | +0.2 | 9 11 15 20 32 | 56 71 | -10.0 -3.8 | -7.7 -1.7
beta | -8 +2 -15 +17 +1 +25 +13 -4 | +3.9 | -3.0 | 12 14 16 19 26 | 60 58 | -7.1 -6.4 | -2.9 -4.4
sector_rise | -4 -1 -1 -7 +1 -1 -1 +5 | -1.0 | -0.2 | 20 18 18 15 16 | 54 45 | -5.9 -9.6 | -0.6 -3.2
rise_in_sector | -1 0 +8 -10 0 -4 -2 +15 | +0.7 | +0.2 | 25 17 16 14 15 | 49 45 | +0.3 -4.5 | -0.1 -3.2
size | 0 0 +7 -10 +3 -3 0 +6 | +0.5 | +2.2 | 25 20 17 14 12 | 48 41 | +3.7 -9.1 | +1.0 -5.0
results_received | +1 -2 +1 +1 +1 +3 0 +4 | +1.3 | +1.8 | 21 17 15 15 19 | 51 49 | -8.3 -8.0 | -4.7 -4.1

TABLE 2. CONDITIONS, OF THE CHART AND OF THE BUSINESS
who meets it, looked at anew every month | how many of the 900 | gain less the average of its index, in each of the eight years | mean of the eight | among the better 40% by the grade: those that meet it less all of these
trend > 0 | 510 | -4 -5 +5 -6 -5 -11 -6 +3 | -3.7 | -2.9
trend < 0 | 376 | -1 +2 -5 +5 -1 +1 +5 -6 | -0.2 | -0.8
trend > 0.2 | 74 | -10 -4 +8 -24 +1 +1 -8 +2 | -4.2 | -1.6
trend < -0.1 | 169 | -18 -8 -20 +11 -3 +1 +10 -8 | -4.4 | -5.1
year_change > 0.5 | 56 | -14 +7 +9 -13 -12 -3 +6 +21 | +0.1 | +5.3
year_change < -0.2 | 149 | -14 -4 -25 +14 -2 0 +3 -17 | -5.6 | -5.0
under_high < 0.02 | 133 | -4 -7 +7 -13 -8 +14 -9 0 | -2.5 | -2.4
trend > 0 and 0.05 < under_high < 0.15 | 203 | -4 -4 +4 -7 -5 -18 -7 +5 | -4.4 | -4.5
under_high > 0.3 | 143 | -17 -5 -27 +15 -5 +1 +7 -12 | -5.5 | -6.0
under_resistance < 0.005 | 117 | +9 -3 +4 -15 -10 +2 -14 -4 | -3.9 | -1.8
over_support < 0.005 | 68 | -5 +2 -1 +21 -2 -8 +3 0 | +1.1 | -0.8
trend > 0 and over_support < 0.03 | 44 | -1 -7 0 -8 -3 -4 -10 +4 | -3.7 | -2.0
rsi < 30 | 44 | +6 +10 -3 +8 +11 +6 +7 -13 | +3.9 | -5.3
rsi > 70 | 65 | +5 -4 -1 -29 -5 -8 -16 -6 | -8.2 | -3.3
rise_week < 0.05 | 45 | +1 -3 -11 +25 +15 -6 -3 -9 | +1.1 | +0.2
quiet_fall == 1 | 17 | -11 +37 -33 +43 +26 +24 -4 -36 | +5.8 | +9.6
notice_week == 1 | 270 | 0 -2 -1 -2 +3 -6 -2 -6 | -2.1 | -1.9
new_shares > 0.05 | 19 | -8 -3 -10 -24 +9 +9 +3 +18 | -0.7 | -
new_shares < -0.02 | 86 | +4 +5 +2 -4 +2 -1 +8 -5 | +1.4 | +0.3
good_quarters == 1 | 355 | +1 0 +5 -1 +2 -3 +1 0 | +0.6 | +0.0
good_quarters < 0.5 | 65 | -9 +1 -15 +13 -10 -4 -2 -7 | -4.1 | -5.0
grade_up > 0.2 | 70 | +3 +4 +5 -1 +3 +5 +6 +4 | +3.6 | +1.4
grade_up < -0.2 | 67 | -7 -4 +1 -1 -4 +8 -2 -4 | -1.7 | -8.5
results_age < 10 and results_received > 0.8 | 34 | -2 -3 +8 +4 +3 +5 +15 -5 | +3.0 | +4.7
results_age < 10 and results_received < 0.2 | 33 | -12 -2 -9 +7 -6 +10 +6 -19 | -3.3 | -10.4
money == 1 | 179 | -6 +3 +5 0 -1 -11 -3 +7 | -0.8 | -0.0
size > 0.9 | 89 | -1 +2 +7 -11 +4 -1 +1 +9 | +1.3 | +2.0
size < 0.1 | 89 | -7 -1 -14 +24 -4 +25 +6 -10 | +2.3 | +0.6
grade > 0.8 and rise_12 > 0.8 | 32 | +3 0 +10 -14 -10 -8 +8 +9 | -0.3 | -2.0
grade > 0.8 and rise_12 < 0.3 | 59 | -4 -5 -8 +9 -3 +13 +15 -5 | +1.5 | -0.2
grade > 0.8 and trend > 0 | 98 | +2 -1 +8 -3 -5 -10 +2 +6 | -0.1 | -1.8
grade > 0.8 and trend < 0 | 79 | -1 -3 -8 +6 -4 +4 +18 -5 | +0.9 | -0.9
grade > 0.8 and swing < 0.3 | 44 | +9 +2 +11 -3 +2 -22 -3 +6 | +0.1 | -1.7
grade > 0.8 and swing > 0.7 | 54 | -7 -6 -1 +4 -3 +25 +19 -2 | +3.6 | +1.9
grade > 0.8 and growth_low > 0.8 | 20 | +1 +7 -3 -8 -8 +12 +13 +17 | +3.9 | +2.1
grade > 0.8 and cash_price > 0.8 | 57 | +2 -6 -7 +7 -7 +4 +13 -3 | +0.2 | -1.5
cash_price > 0.8 and rise_12 > 0.6 | 28 | -5 0 -3 -10 -16 +14 +15 +8 | +0.5 | -1.9
cash_profit > 0.8 and growth_low > 0.8 | 41 | -1 -1 +4 -9 -1 +20 +7 +17 | +4.7 | +3.9
cash_profit > 0.8 and cash_price < 0.3 | 34 | -2 +1 0 -8 -2 +23 +13 +6 | +3.7 | -1.3
grade < 0.2 and trend < 0 | 79 | -12 0 -7 +13 -9 -5 -1 0 | -2.7 | -

TABLE 3. ONE LIST, AND ONE CHANGE OF IT AT A TIME
what is changed | gain a year less the S&P 500 in the pairs A B C D | mean | more a year than THE LIST, and the standard error of that | deepest fall within a pair in percent, mean of the four | of 100 purchases, until they were sold or the pair was over: gained, lost 20% or more, gained 50% or more | new ones in a year
THE LIST | +2 -3 -6 +4 | -0.7 | - | 23 | 72 10 13 | 3
may_buy: place >= 0.5; sell: place < 0.5 | -1 -2 -2 -1 | -1.5 | -0.4 ±1.3 | 24 | 66 12 14 | 8
may_buy: place >= 0.5 | -3 -3 -2 +2 | -1.4 | -0.7 ±1.1 | 24 | 69 10 13 | 4
may_buy: place >= 0.5 and swing < 0.5 | +3 +3 -5 -2 | -0.3 | +0.5 ±1.3 | 20 | 74 9 14 | 3
may_buy: place >= 0.5 and swing > 0.7 | -3 -1 +1 -2 | -1.6 | -0.9 ±1.7 | 25 | 67 15 15 | 5
sell: place < 0.5 | +4 -2 -6 +3 | -0.4 | +0.4 ±0.7 | 23 | 71 7 12 | 7
sell: place < 0.1 | +1 -1 -5 -1 | -1.4 | -0.6 ±0.6 | 23 | 73 11 17 | 2
sell: place < 0 | 0 -1 -4 +1 | -1.1 | -0.2 ±1.1 | 24 | 74 14 19 | 1
sell: place < 0.25 or under_top > 0.2 | +2 +2 -13 -7 | -4.0 | -2.7 ±1.1 | 22 | 58 16 14 | 13
sell: place < 0.25 or under_top > 0.3 | +2 +1 -11 -8 | -4.0 | -2.6 ±1.0 | 22 | 65 17 20 | 7
sell: place < 0.25 or gain < -0.15 | +3 -1 -11 -2 | -2.4 | -1.5 ±0.7 | 22 | 61 14 16 | 8
sell: place < 0.25 or gain < -0.25 | +3 -3 -10 -2 | -3.0 | -1.9 ±0.6 | 23 | 64 22 15 | 5
sell: place < 0.25 or gain > 0.5 | +2 -1 -6 -4 | -2.2 | -1.1 ±0.8 | 23 | 66 10 12 | 7
sell: place < 0.25 or gain > 1 | +2 0 -6 -3 | -2.0 | -1.0 ±0.7 | 22 | 69 9 12 | 5
sell: place < 0.25 or months_held >= 12 | +3 +3 -11 -3 | -1.8 | -0.8 ±1.3 | 22 | 67 7 6 | 16
sell: place < 0.4 and above_200 < 0.3 | +2 -2 -5 +4 | -0.2 | +0.4 ±0.3 | 23 | 73 11 14 | 3
sell: place < 0.25 or new_shares > 0.05 | +2 -1 -6 +4 | -0.2 | +0.4 ±0.3 | 22 | 70 4 16 | 3
stocks: 10; sector_max: 2 | -2 -2 -6 +8 | -0.4 | -0.1 ±0.8 | 24 | 70 7 11 | 2
stocks: 15; sector_max: 3 | +1 -4 -5 +6 | -0.6 | -0.0 ±0.4 | 24 | 73 9 12 | 2
sector_max: 20 | +1 0 -5 +1 | -0.8 | +0.2 ±0.9 | 24 | 75 6 17 | 3
sector_max: 2 | +3 -5 -14 -3 | -5.0 | -4.3 ±1.2 | 23 | 65 12 9 | 4
medium_max: 0 | +3 -2 -10 -7 | -3.9 | -2.8 ±1.0 | 22 | 72 8 9 | 3
may_buy: place >= 0.5 and swing < 0.7 and medium == 1 | +2 -1 -1 +2 | +0.5 | +1.7 ±1.4 | 24 | 74 6 15 | 3
every: 3 | +1 -2 -6 +4 | -0.6 | +0.1 ±0.2 | 23 | 71 14 15 | 2
every: 6 | 0 -2 -6 +2 | -1.2 | -0.4 ±0.3 | 23 | 70 15 15 | 2
every: 12; even: 12 | 0 -1 -6 -1 | -1.9 | -1.0 ±0.5 | 23 | 70 13 15 | 2
even: 0 | +2 -3 -8 +6 | -0.8 | -0.0 ±0.6 | 23 | 72 10 13 | 3
even: 1 | +2 -3 -5 +3 | -0.7 | +0.1 ±0.1 | 23 | 72 10 13 | 3
weight: 1/(0.2+swing) | +2 -1 -8 0 | -1.7 | -0.8 ±0.7 | 21 | 72 10 13 | 3
weight: 0.1+size | +1 -2 -7 +7 | -0.1 | +0.4 ±0.4 | 22 | 72 10 13 | 3
weight: place | +2 -2 -6 +6 | -0.0 | +0.5 ±0.2 | 23 | 72 10 13 | 3
may_buy: place >= 0.5 and swing < 0.7 and above_200 > 0.5 | +2 +2 -4 -3 | -0.6 | +0.5 ±0.9 | 21 | 69 10 12 | 3
may_buy: place >= 0.5 and swing < 0.7 and above_200 < 0.5 | +4 0 -4 -2 | -0.6 | +0.1 ±0.7 | 22 | 73 8 17 | 3
may_buy: place >= 0.5 and swing < 0.7 and rise_1 < 0.3 | +2 +1 -7 -2 | -1.6 | -0.3 ±1.0 | 22 | 72 8 12 | 3
may_buy: place >= 0.5 and swing < 0.7 and rise_12 > 0.5 | +1 0 -4 -2 | -1.1 | -0.3 ±0.9 | 22 | 68 11 15 | 3
may_buy: place >= 0.5 and swing < 0.7 and rsi < 40 | -1 +1 -9 -6 | -4.0 | -2.0 ±1.3 | 22 | 66 13 14 | 5
may_buy: place >= 0.5 and swing < 0.7 and results_received > 0.5 | +2 -2 -10 -4 | -3.3 | -2.1 ±0.7 | 23 | 66 13 10 | 3
may_buy: place >= 0.5 and swing < 0.7 and grade_up > 0 | +3 -1 -8 +4 | -0.6 | -1.4 ±1.2 | 22 | 74 9 12 | 3
may_buy: place >= 0.5 and swing < 0.7 and trend > 0 | +2 +1 -4 -2 | -0.7 | +0.1 ±0.7 | 21 | 69 8 12 | 3
may_buy: place >= 0.5 and swing < 0.7 and trend < 0 | +1 -2 -5 -2 | -1.9 | -1.1 ±1.0 | 23 | 72 8 15 | 4
may_buy: place >= 0.5 and swing < 0.7 and under_high > 0.15 | 0 -2 -6 0 | -2.3 | -1.5 ±1.2 | 23 | 69 9 13 | 4
may_buy: place >= 0.5 and swing < 0.7 and over_support < 0.05 | +1 0 -7 -4 | -2.6 | -1.5 ±1.0 | 21 | 69 12 14 | 4
may_buy: place >= 0.5 and swing < 0.7 and under_resistance < 0.01 | +1 +1 -4 -8 | -2.3 | -1.2 ±1.4 | 21 | 72 7 9 | 4
sell: place < 0.25 or trend < -0.1 | +3 +2 -14 -5 | -3.7 | -2.3 ±1.3 | 21 | 54 8 10 | 19
sell: place < 0.25 or over_support < 0.005 | +4 +3 -11 -5 | -2.5 | -1.3 ±1.0 | 22 | 59 6 8 | 16
sell: place < 0.25 or rsi > 75 | +1 -1 -8 -3 | -2.8 | -1.5 ±0.7 | 23 | 70 8 4 | 9
may_buy: place >= 0.5 and swing < 0.7 and not new_shares > 0.05 | +2 -3 -6 +4 | -0.7 | +0.0 ±0.0 | 23 | 72 10 13 | 3
invested: where(market_trend < 0, 0.5, 1) | -5 -4 -12 +1 | -5.2 | -4.4 ±1.3 | 20 | 72 10 13 | 3
invested: where(market_trend < 0, 0, 1) | -11 -6 -19 -3 | -9.9 | -8.8 ±2.7 | 20 | 72 10 13 | 3
invested: where(market_fall > 0.1, 0.5, 1) | -5 -5 -12 0 | -5.5 | -4.6 ±1.5 | 19 | 72 10 13 | 3
invested: where(vix > 25, 0.5, 1) | -2 -4 -16 +3 | -4.6 | -3.5 ±1.5 | 20 | 72 10 13 | 3
invested: where(breadth < 0.4, 0.5, 1) | -3 -4 -12 +1 | -4.6 | -4.0 ±1.4 | 20 | 72 10 13 | 3
invested: where(curve < 0, 0.5, 1) | +2 -3 +2 -8 | -1.7 | -2.1 ±1.4 | 19 | 72 10 13 | 3

TABLE 4. THE ALGORITHMS OF THE FIRST ROUND
Each has a letter instead of its maker's name. What is not said is as in THE LIST. Measured from 84 beginnings, and THE LIST once more in the same way (table 3: from 16)
name | gain a year less the S&P 500 in the pairs A B C D | mean | more a year than THE LIST, and the standard error of that | deepest fall within a pair, mean of the four | of 100 purchases: gained, lost 20% or more, gained 50% or more | new ones in a year
THE LIST | +2 -2 -8 +2 | -1.2 | - | 23 | 71 11 12 | 3
K | +2 0 -7 +4 | -0.2 | +0.9 ±0.4 | 22 | 70 5 16 | 3
L | +5 0 0 -4 | +0.4 | +1.6 ±2.4 | 16 | 83 2 12 | 1
M | +5 +5 -1 -3 | +1.5 | +2.7 ±1.8 | 18 | 77 8 17 | 2
N | -1 +5 +3 -1 | +1.5 | +3.4 ±2.1 | 19 | 79 5 8 | 2
O | -1 -2 -26 -13 | -10.3 | -6.9 ±3.8 | 23 | 68 14 5 | 1
P | +5 -1 +2 +1 | +1.7 | +2.9 ±1.7 | 20 | 70 6 11 | 3
Q | +1 +4 +5 -1 | +1.9 | +3.4 ±2.9 | 17 | 80 6 16 | 2
What they are, in their makers' words (the 48 examples that some of them mention were a table of the first round):
K: Steady quality. score: today; sell: place < 0.25 or new_shares > 0.05; weight: place. Why: Buys high steady quality and skips the wildest prices, then sells if that rank is lost or the firm issues many new shares, with a little more money in the higher ranks. It stays invested and does not sell on a price dip, because both of those lost money in the learning years.
L: Large and very profitable, held long. score: size + mean(cash_profit, grade); every: 3. Why: The leaders of each index that also earn much cash have advantages that are hard to attack, and they seldom collapse. It uses neither price trend nor growth, and trades very little.
M: Steady Cash Generators. score: mean(today, cash_profit); may_buy: place >= 0.5 and swing < 0.5; sell: place < 0.25 or new_shares > 0.05; weight: place; even: 1. Why: It buys highly profitable and steadily growing companies with low volatility, and sells them if fundamentals drop or shares are diluted, reducing large losses.
N: Cash Profit with Patience. score: where(known(cash_profit), cash_profit, grade). Why: Prefer cash profitability, using grade when cash profitability is unavailable rather than treating missing reporting as poor quality. A volatility ceiling and a wide gap between entry and exit seek fewer severe losses and less trading without selling merely because prices fell.
O: Shareholder Yield. score: mean(payout, dividend); may_buy: place >= 0.5 and swing < 0.6. Why: Targets companies returning capital to shareholders through dividends and buybacks, which historically provides downside protection during turbulent market conditions.
P: Profitable steady growers that already rise. score: mean(cash_profit, grade) + 0.5*growth_low + 0.5*rise_12; sell: place < 0.4. Why: Cash profitability lasts for years, steady growth shows that the business can still expand, and a good past year shows that the market has begun to agree. Very jumpy stocks are not bought because they give the most large losses; a holding is sold only when its rank has clearly fallen.
Q: Cash on assets. score: cash_profit; sell: place < 0.25 or new_shares > 0.05; weight: place. Why: Ranks by cash profit on assets, the profitability figure that led in most learning years, instead of the grade, which also rewards being cheap. Same buy and sell rules, so only the idea changes; banks and similar firms have no such figure and are left out.

TABLE 5. ONE CHANGE AT A TIME IN EACH OF THEM
Gain a year less the S&P 500, mean of the four pairs, from 16 beginnings. Columns: as written | no limit on swing | swing < 0.5 | sell: place < 0.1 | sell: place < 0.25 | sell: place < 0.4 | sell: place < 0.5 | 10 stocks, 2 of a sector | 15 stocks, 3 of a sector | a look every 3 months | a look every 12 months | S&P 500 only | MidCap only
THE LIST | -0.7 | -1.4 | -0.3 | -1.4 | -0.7 | -1.1 | -0.4 | -0.4 | -0.6 | -0.6 | -1.9 | -3.9 | +0.5
K | +0.4 | -1.0 | +1.2 | +0.6 | +0.4 | -0.3 | +0.3 | +0.1 | +0.3 | +0.2 | -1.5 | -3.5 | +1.6
L | +0.6 | +4.9 | +0.5 | +0.7 | +0.6 | +0.5 | +0.6 | +2.1 | +1.1 | +0.6 | +0.1 | -2.6 | +1.5
M | +1.4 | +2.0 | +1.4 | +1.6 | +1.4 | +2.3 | +2.3 | +3.7 | +1.5 | +2.2 | +0.6 | -0.7 | +2.1
N | +2.1 | -0.8 | +0.4 | +2.0 | +2.1 | +2.3 | +2.5 | +4.3 | +3.0 | +1.8 | +2.2 | +0.9 | +2.3
O | -10.5 | -11.5 | -10.4 | -10.9 | -10.5 | -9.6 | -8.3 | -11.6 | -10.5 | -10.2 | -9.9 | -8.0 | -10.4
P | +1.7 | +0.3 | +2.0 | +1.8 | +1.2 | +1.7 | +2.7 | +2.3 | +1.8 | +1.7 | +1.2 | -0.6 | +3.8
Q | +2.7 | -0.1 | -0.2 | +2.7 | +2.7 | +2.4 | +2.7 | +4.4 | +2.7 | +2.5 | +1.7 | -0.0 | +0.8

TABLE 6. VOTES
The first algorithms of the four makers (K, M, N, P) put together by the rule that will make the joint one out of your last ones: of two both must agree, of three two, of four three. Columns and beginnings as in table 4
K+M | +6 +5 -2 +1 | +2.4 | +3.2 ±1.4 | 19 | 79 7 18 | 2
K+N | +4 +3 +3 0 | +2.7 | +3.9 ±1.4 | 20 | 81 6 19 | 2
K+P | +4 -1 -1 +3 | +1.3 | +2.3 ±1.0 | 21 | 73 5 14 | 2
M+N | +5 +6 +2 -5 | +1.9 | +3.6 ±2.1 | 17 | 78 3 17 | 1
M+P | +5 +5 0 -1 | +1.8 | +3.3 ±1.7 | 18 | 78 3 14 | 2
N+P | +5 +5 +3 +1 | +3.6 | +4.7 ±1.9 | 19 | 85 3 13 | 2
K+M+N | +4 +3 +1 +3 | +2.8 | +3.8 ±1.5 | 20 | 77 7 20 | 2
K+M+P | +4 0 -2 +2 | +1.2 | +2.6 ±1.0 | 21 | 74 4 12 | 3
K+N+P | +5 +2 +2 +2 | +3.0 | +4.2 ±1.4 | 20 | 80 6 15 | 3
M+N+P | +6 +3 +4 0 | +3.4 | +4.6 ±1.8 | 19 | 81 4 15 | 2
K+M+N+P | +5 +3 +1 +2 | +2.9 | +4.0 ±1.4 | 20 | 80 4 17 | 2

TABLE 7. TWO FIGURES AT A TIME
score = mean(a, b), with may_buy and sell of THE LIST: gain a year less the S&P 500, mean of the four pairs, from 6 beginnings. 1-a is the least of a. grade_up is added, not averaged. Columns in the order of the rows; where a figure meets itself it stands alone
name | with each of the 25 | mean with the 24 others
grade | +1 0 0 +1 -3 0 -1 -2 0 -4 -4 -5 -7 -3 -6 -1 +1 -2 +1 0 0 0 -1 -4 -1 | -1.7
cash_profit | 0 +2 +2 +1 -5 +1 -4 -6 -1 +1 -1 -4 -5 -3 -7 0 -1 -1 +2 -1 -2 -4 -1 -5 0 | -1.9
profit_equity | 0 +2 -2 -2 -2 -1 -3 -3 0 -1 -5 -6 -7 -4 -5 -2 +1 -2 -2 -1 -3 -3 -2 -6 +1 | -2.4
gross_profit | +1 +1 -2 -3 -7 0 -9 -12 -1 -3 -6 -8 -5 -1 -7 0 -1 -3 -3 -1 -4 -6 -2 -8 -6 | -3.9
net_margin | -3 -5 -2 -7 -7 -4 -6 -7 -6 -4 -8 -10 -10 -6 -9 +1 -1 -5 -4 -5 -6 -6 -3 -7 -4 | -5.3
sales_assets | 0 +1 -1 0 -4 -4 -5 -7 -4 -4 -7 -6 -4 -5 -8 -4 -3 -5 -2 -2 -3 -7 -2 -5 -1 | -3.7
growth_low | -1 -4 -3 -9 -6 -5 -5 -6 -4 -5 -11 -9 -8 -4 -8 -3 0 -6 -2 -2 -5 -5 -6 -9 -2 | -5.2
growth | -2 -6 -3 -12 -7 -7 -6 -11 -8 -6 -12 -11 -7 -4 -6 -7 -2 -8 -6 -7 -7 -8 -7 -9 -4 | -6.7
profit_up | 0 -1 0 -1 -6 -4 -4 -8 -8 -7 -8 -10 -8 -6 -7 -2 -1 -6 -1 -3 -3 -6 -4 -8 0 | -4.4
grade_up | -4 +1 -1 -3 -4 -4 -5 -6 -7 -7 -8 -8 -7 -8 -6 -3 -6 -6 -4 -3 -4 -5 -6 -8 -5 | -5.0
cash_price | -4 -1 -5 -6 -8 -7 -11 -12 -8 -8 -8 -9 -7 -8 -9 -3 -6 -7 -6 -6 -5 -6 -6 -7 -6 | -6.7
operating_price | -5 -4 -6 -8 -10 -6 -9 -11 -10 -8 -9 -10 -8 -6 -11 -5 -7 -8 -9 -7 -7 -7 -9 -8 -8 | -7.7
profit_price | -7 -5 -7 -5 -10 -4 -8 -7 -8 -7 -7 -8 -8 -6 -9 -3 -6 -6 -3 -4 -5 -5 -7 -7 -8 | -6.2
sales_price | -3 -3 -4 -1 -6 -5 -4 -4 -6 -8 -8 -6 -6 -6 -9 -6 -3 -4 0 -2 -4 -4 -4 -5 -5 | -4.7
payout | -6 -7 -5 -7 -9 -8 -8 -6 -7 -6 -9 -11 -9 -9 -8 -4 -4 -7 -5 -3 -5 -7 -4 -7 -8 | -6.8
research | -1 0 -2 0 +1 -4 -3 -7 -2 -3 -3 -5 -3 -6 -4 -2 +1 -5 -2 -2 -1 -2 -4 -3 -6 | -2.8
1-share_growth | +1 -1 +1 -1 -1 -3 0 -2 -1 -6 -6 -7 -6 -3 -4 +1 -1 -2 -3 +1 0 -2 -3 -5 -1 | -2.2
1-asset_growth | -2 -1 -2 -3 -5 -5 -6 -8 -6 -6 -7 -8 -6 -4 -7 -5 -2 -3 -3 -3 -5 -6 -6 -8 -4 | -4.9
1-debt | +1 +2 -2 -3 -4 -2 -2 -6 -1 -4 -6 -9 -3 0 -5 -2 -3 -3 0 -2 -2 -3 -2 -6 0 | -2.8
rise_12 | 0 -1 -1 -1 -5 -2 -2 -7 -3 -3 -6 -7 -4 -2 -3 -2 +1 -3 -2 -2 -2 -4 -4 -7 -2 | -3.0
rise_6 | 0 -2 -3 -4 -6 -3 -5 -7 -3 -4 -5 -7 -5 -4 -5 -1 0 -5 -2 -2 -5 -4 -4 -7 -2 | -3.8
near_high | 0 -4 -3 -6 -6 -7 -5 -8 -6 -5 -6 -7 -5 -4 -7 -2 -2 -6 -3 -4 -4 -6 -3 -8 -5 | -4.9
sector_rise | -1 -1 -2 -2 -3 -2 -6 -7 -4 -6 -6 -9 -7 -4 -4 -4 -3 -6 -2 -4 -4 -3 -6 -7 -3 | -4.2
1-swing | -4 -5 -6 -8 -7 -5 -9 -9 -8 -8 -7 -8 -7 -5 -7 -3 -5 -8 -6 -7 -7 -8 -7 -8 -7 | -6.7
size | -1 0 +1 -6 -4 -1 -2 -4 0 -5 -6 -8 -8 -5 -8 -6 -1 -4 0 -2 -2 -5 -3 -7 +1 | -3.6

TABLE 8. WHAT BECAME OF THE PURCHASES
1228 purchases of the algorithms of table 4 and of THE LIST (the same company in the same month counts once), a year after the purchase, or at the end of the pair, half a year at the least. They are cut into thirds by what was known on the evening of the purchase: the third with the least of it | the middle | the most. In each third three numbers: average gain less the average of its index | of 100 how many lost 20% or more | of 100 how many gained 30% or more. All together: +3.7 14 21
grade | +3.0 17 24 | +2.2 12 17 | +5.8 12 23
cash_profit | -0.5 22 17 | +11.1 4 29 | +6.8 8 24
growth_low | +1.7 16 15 | +8.3 8 25 | +1.1 17 24
cash_price | +10.3 9 28 | +4.5 9 22 | +2.6 15 20
sales_price | +5.8 13 26 | +2.8 16 20 | +1.7 14 19
share_growth | +5.7 13 21 | +3.3 9 19 | +1.9 19 23
debt | +6.8 7 25 | +4.7 13 23 | +4.1 17 20
asset_growth | +1.6 16 19 | +2.8 12 21 | +2.6 16 26
research | -1.1 17 16 | +4.7 15 23 | +7.5 10 24
rise_12 | -1.7 20 15 | +5.6 14 22 | +7.1 8 27
rise_1 | +4.3 19 23 | +2.1 13 20 | +4.7 10 21
near_high | +0.2 21 20 | +4.8 13 22 | +6.1 7 23
above_200 | +1.3 20 19 | +3.8 12 20 | +5.9 9 24
swing | +4.9 7 17 | +4.8 16 24 | +1.4 19 23
own_swing | +4.8 10 18 | +4.6 12 23 | +1.6 20 22
beta | +6.0 10 21 | +0.5 15 17 | +4.5 16 25
size | +0.7 21 20 | +1.7 13 20 | +8.6 8 25
sector_rise | +1.2 18 21 | +4.6 13 20 | +5.2 10 22
grade_up | +2.0 10 20 | +3.1 10 24 | -0.2 13 22
results_received | +5.1 13 22 | +2.9 14 23 | +2.8 14 19
new_shares | +3.2 13 20 | +5.8 7 23 | +2.0 21 21
market_trend | +0.2 4 30 | +2.9 25 14 | +7.9 12 20
vix | +4.0 24 15 | +8.3 9 18 | -1.3 8 30""",
    "two": """TABLE 1. THE FIGURES
name | the fifth with the most of it, chosen anew every month: gain less the average of its index, in each of the eight years (A1 A2 B1 B2 C1 C2 D1 D2) | mean of the eight | mean of the fifth with the least of it | of 100 companies that lost 20% or more within a year, from the fifth with the least to the fifth with the most | average place (0 to 100) at the beginning of a pair of the tenth that then rose most, and of the tenth that fell most | list of 20 by the most of it, and by the least of it: gain a year less the S&P 500 | the same with the grade: score = grade + figure, and grade + (1 - figure)
grade | +7 +2 +2 -1 +7 +1 +4 +4 | +3.3 | -3.3 | 14 14 11 11 11 | 56 41 | +3.0 -8.1 | - -
today | +1 +5 +6 -2 +3 +1 0 0 | +1.9 | -0.4 | 14 10 12 12 13 | 54 43 | +3.1 - | - -
cash_profit | -2 +5 +8 +4 -2 -3 -1 +1 | +1.3 | -0.8 | 20 11 14 11 15 | 59 51 | -1.0 -3.7 | +5.2 +2.4
profit_assets | -1 +4 +9 +2 -3 -6 -3 -2 | +0.1 | +0.6 | 14 9 11 11 15 | 48 46 | -1.7 -1.5 | +3.9 -0.6
profit_equity | +2 +3 +5 0 -1 +1 -1 -1 | +0.9 | +1.7 | 15 9 11 12 13 | 48 42 | -0.7 +4.1 | +2.8 +1.0
gross_profit | +2 -2 -3 +7 -3 -6 -11 -1 | -2.2 | +1.3 | 13 12 13 15 19 | 50 51 | -4.7 +3.5 | +2.7 +4.1
net_margin | -5 +1 0 +2 +2 -5 0 -5 | -1.1 | +2.5 | 17 13 12 11 10 | 41 41 | +1.0 +2.0 | +3.4 +4.7
sales_assets | +1 -1 -4 -2 +3 +3 -2 0 | +0.0 | -4.1 | 16 14 13 13 15 | 62 55 | +5.4 -4.7 | +3.5 +3.3
paper_profit | +2 -1 +4 -4 -8 +1 +5 -6 | -0.8 | +2.2 | 16 14 12 12 16 | 38 42 | -2.2 +2.9 | +4.9 +2.7
growth | -4 -2 +9 -4 -1 +5 +2 -5 | -0.1 | +0.6 | 13 10 10 12 16 | 50 49 | -5.5 -3.9 | +3.1 +1.4
growth_before | -3 -2 +3 -1 -6 -4 +3 -11 | -2.6 | +0.9 | 13 10 10 11 16 | 50 52 | -7.9 +0.8 | +3.7 +3.1
growth_low | -4 -2 +8 -2 -1 -7 -1 -8 | -2.2 | +0.7 | 14 11 10 9 17 | 50 47 | -7.7 +2.6 | +4.9 +1.3
profit_up | -2 +1 -4 -1 -4 0 +5 +3 | -0.1 | +1.8 | 15 10 7 10 15 | 47 47 | +4.6 +2.0 | +3.3 +3.5
cash_profit_up | +1 -1 +3 -6 -3 +1 +5 +2 | +0.2 | +0.7 | 15 12 10 12 15 | 49 47 | +0.8 -3.3 | +2.9 +2.2
margin_up | -2 +1 -5 +1 0 -1 +7 0 | +0.1 | +1.5 | 14 11 10 11 13 | 46 48 | +2.9 +2.2 | +0.8 +5.1
asset_growth | -1 -1 +7 0 -3 -7 -2 -8 | -1.8 | +0.4 | 14 11 9 11 17 | 47 50 | -4.5 +4.1 | +3.5 +3.1
research | +5 +7 +8 +3 -6 -4 +5 +14 | +4.0 | - | - | 57 51 | +7.5 +1.6 | +6.4 +5.4
profit_price | +3 -2 +2 -7 +5 +2 +4 -1 | +0.9 | -0.7 | 20 13 9 10 10 | 44 40 | +1.6 +1.9 | +6.2 +1.4
cash_price | +9 +2 -4 -3 +8 +6 -1 +7 | +3.0 | -3.4 | 17 15 11 12 14 | 52 40 | +4.1 -0.8 | +5.0 +2.3
operating_price | +8 -3 -2 -3 +7 +7 +1 +8 | +2.9 | -0.9 | 21 13 9 11 14 | 48 42 | +6.4 -1.5 | +6.9 +1.3
sales_price | +8 0 0 -4 +10 +7 +3 +4 | +3.6 | -2.7 | 15 11 10 11 14 | 57 50 | +10.6 -4.4 | +8.4 +1.4
book_price | +2 -4 -5 -5 +9 +4 +5 +3 | +1.1 | -0.3 | 18 13 12 10 10 | 48 49 | +3.4 +3.3 | +5.6 +4.2
payout | +8 -1 0 +1 +9 +2 +3 +8 | +3.7 | -1.9 | 17 15 10 9 10 | 50 40 | +5.2 -3.0 | +3.7 +3.3
dividend | -6 +4 -7 +5 +8 +3 -2 +4 | +1.2 | -1.1 | 20 15 10 8 8 | 43 38 | +0.4 -5.0 | +3.7 +6.8
share_growth | -7 +2 -5 0 -4 -4 +3 -3 | -2.3 | +3.3 | 11 11 11 14 15 | 45 56 | -6.8 +3.3 | +3.8 +5.0
debt | 0 +2 -5 +5 -2 0 0 0 | -0.0 | +0.4 | 17 11 12 12 12 | 49 51 | +0.9 -3.1 | +0.8 +3.5
rise_12 | +3 -3 +3 +1 -8 +4 -1 +4 | +0.4 | -1.1 | 15 11 10 11 16 | 44 48 | -4.2 -1.7 | +3.0 +3.4
rise_6 | +4 -1 +1 -2 -6 +1 +2 -3 | -0.4 | -0.3 | 15 11 10 11 15 | 47 49 | +5.3 -9.7 | +2.8 +2.0
rise_1 | 0 -1 -4 0 -8 -10 +8 -7 | -2.6 | +1.3 | 16 10 10 11 14 | 52 53 | -2.3 -5.2 | +4.8 +2.8
rise_week | 0 +2 -2 -4 -10 -9 +8 -4 | -2.2 | +3.4 | 14 11 11 12 14 | 56 50 | -8.2 -2.5 | +0.2 +1.1
near_high | 0 -1 +1 +2 -10 +1 0 -9 | -2.3 | +1.0 | 18 13 10 10 11 | 43 40 | -3.6 -5.8 | +2.9 +5.7
above_200 | +3 -2 0 0 -8 -3 +4 -7 | -1.5 | -0.9 | 16 10 10 11 15 | 49 48 | +2.1 -8.7 | +2.6 +5.4
swing | +2 -2 -7 -6 +4 +1 +14 -1 | +0.8 | +0.2 | 6 9 11 15 21 | 59 67 | +1.1 +0.7 | +8.9 +2.7
own_swing | +2 -4 -6 -6 0 +2 +11 +1 | +0.1 | +0.7 | 6 8 11 15 21 | 58 67 | +1.7 -0.1 | +10.5 +2.8
beta | +4 -5 -1 -11 +8 -2 +18 +5 | +2.0 | -0.6 | 11 13 12 12 13 | 53 59 | -3.7 -0.5 | -0.8 +2.7
sector_rise | +1 +3 +2 +3 -4 +11 +7 +18 | +5.2 | +1.8 | 11 14 12 11 13 | 46 51 | -1.5 -2.5 | +1.2 +3.8
rise_in_sector | +2 -1 +4 0 -8 -1 +1 +2 | -0.2 | -0.2 | 14 11 10 11 15 | 48 47 | -0.5 +1.1 | +3.2 +3.8
size | -2 +2 +7 +3 -5 -6 +2 -5 | -0.4 | +0.8 | 16 12 12 10 12 | 51 43 | -1.5 +0.9 | +4.4 +2.0
results_received | +3 -1 +2 -3 -4 -4 -1 0 | -1.1 | +0.2 | 16 10 10 10 15 | 51 46 | -2.1 -0.5 | +2.9 +0.3

TABLE 2. CONDITIONS, OF THE CHART AND OF THE BUSINESS
who meets it, looked at anew every month | how many of the 900 | gain less the average of its index, in each of the eight years | mean of the eight | among the better 40% by the grade: those that meet it less all of these
trend > 0 | 564 | 0 +1 +1 +1 -2 -3 +1 -5 | -0.7 | -0.5
trend < 0 | 323 | -1 0 -5 -2 +8 0 -4 +5 | +0.4 | +1.7
trend > 0.2 | 111 | +3 +2 0 -4 -5 -1 +12 -9 | -0.3 | -0.9
trend < -0.1 | 125 | -5 -8 -15 -5 +5 -2 -5 +2 | -4.1 | -1.8
year_change > 0.5 | 120 | +3 +2 -1 -3 -8 +7 +12 +1 | +1.5 | -1.1
year_change < -0.2 | 91 | -11 -17 -11 0 +3 +3 -1 -3 | -4.7 | +0.4
under_high < 0.02 | 166 | 0 -5 0 +1 -11 +1 -2 -25 | -5.1 | -4.1
trend > 0 and 0.05 < under_high < 0.15 | 223 | 0 +3 +4 +1 +1 -1 +1 -2 | +0.9 | +0.4
under_high > 0.3 | 95 | +1 -19 -15 -5 +3 -6 +1 +3 | -4.7 | -0.1
under_resistance < 0.005 | 130 | -2 -3 -1 -4 -15 -4 +10 -23 | -5.1 | -4.0
over_support < 0.005 | 58 | -1 -4 -7 +3 0 +14 -20 +3 | -1.5 | -0.3
trend > 0 and over_support < 0.03 | 45 | +3 +8 -2 +14 -4 +7 -12 0 | +1.5 | -6.9
rsi < 30 | 40 | -6 +2 -6 +3 +18 +14 -16 +5 | +1.9 | -2.6
rsi > 70 | 76 | -3 -8 -2 -2 -9 +2 +7 -17 | -4.2 | +0.8
rise_week < 0.05 | 45 | +4 -9 -1 -3 +15 +22 0 +2 | +3.9 | +2.3
quiet_fall == 1 | 10 | - - -57 -1 +2 +32 +36 +9 | +3.4 | +39.3
notice_week == 1 | 262 | +1 -2 -2 +1 0 0 +2 +2 | +0.3 | -0.1
new_shares > 0.05 | 21 | -25 -3 -12 -13 +8 -21 +3 -13 | -9.5 | -
new_shares < -0.02 | 74 | +10 +4 +3 -4 +9 -4 +5 -5 | +2.4 | +0.7
good_quarters == 1 | 394 | -1 +2 +2 +1 0 -3 -2 +1 | -0.1 | -0.4
good_quarters < 0.5 | 62 | -5 -9 -10 -5 -12 +4 +15 -1 | -2.9 | -21.4
grade_up > 0.2 | 80 | +6 +6 -1 -4 +2 +5 +5 0 | +2.4 | +0.8
grade_up < -0.2 | 77 | +2 +6 -2 +1 +3 -3 -2 +6 | +1.5 | -5.5
results_age < 10 and results_received > 0.8 | 33 | +5 +2 -2 -6 -19 -3 +4 +26 | +0.9 | +4.8
results_age < 10 and results_received < 0.2 | 33 | 0 +5 -9 -1 +10 -5 0 +5 | +0.7 | +2.3
money == 1 | 185 | -2 +2 -4 0 +7 -4 -1 -6 | -0.9 | -0.4
size > 0.9 | 89 | -3 +2 +8 +7 -8 -9 +3 -1 | -0.2 | +0.8
size < 0.1 | 89 | +6 -2 -10 +6 +9 +4 -7 +7 | +1.7 | +1.6
grade > 0.8 and rise_12 > 0.8 | 33 | +5 +3 -2 +5 +7 +5 +1 +3 | +3.5 | +1.3
grade > 0.8 and rise_12 < 0.3 | 58 | +7 +2 +3 -4 +8 0 +2 +6 | +3.0 | +0.8
grade > 0.8 and trend > 0 | 109 | +6 +3 +2 +2 +5 -1 +5 +3 | +3.3 | +1.1
grade > 0.8 and trend < 0 | 69 | +9 +1 0 -7 +27 +3 +2 +7 | +5.1 | +2.9
grade > 0.8 and swing < 0.3 | 43 | +3 +3 +5 -1 +1 +12 -3 -3 | +2.2 | +0.1
grade > 0.8 and swing > 0.7 | 57 | +6 +3 -3 -2 +16 0 +11 +13 | +5.3 | +3.2
grade > 0.8 and growth_low > 0.8 | 25 | 0 +3 +8 +3 +7 -9 +4 -7 | +0.9 | -1.2
grade > 0.8 and cash_price > 0.8 | 57 | +12 +1 -2 +1 +13 +2 +2 +7 | +4.5 | +2.4
cash_price > 0.8 and rise_12 > 0.6 | 37 | +10 -1 0 +2 +14 +14 +9 0 | +6.1 | +3.8
cash_profit > 0.8 and growth_low > 0.8 | 50 | -5 +8 +16 +6 -5 -12 +3 -6 | +0.6 | -2.1
cash_profit > 0.8 and cash_price < 0.3 | 39 | -6 +1 +13 +12 -14 -11 -4 +2 | -0.8 | -7.1
grade < 0.2 and trend < 0 | 67 | -14 -8 -17 -1 +10 -5 -2 +8 | -3.7 | -

TABLE 3. ONE LIST, AND ONE CHANGE OF IT AT A TIME
what is changed | gain a year less the S&P 500 in the pairs A B C D | mean | more a year than THE LIST, and the standard error of that | deepest fall within a pair in percent, mean of the four | of 100 purchases, until they were sold or the pair was over: gained, lost 20% or more, gained 50% or more | new ones in a year
THE LIST | +6 -1 +14 +4 | +5.8 | - | 17 | 58 18 11 | 3
may_buy: place >= 0.5; sell: place < 0.5 | +4 -8 +9 +7 | +3.1 | -2.3 ±1.4 | 21 | 55 18 4 | 8
may_buy: place >= 0.5 | +5 -4 +11 +5 | +4.5 | -1.1 ±1.2 | 19 | 55 25 6 | 3
may_buy: place >= 0.5 and swing < 0.5 | +9 0 +11 -5 | +3.8 | -1.9 ±1.4 | 16 | 61 8 10 | 3
may_buy: place >= 0.5 and swing > 0.7 | +4 0 +3 +18 | +6.3 | +0.6 ±2.6 | 21 | 58 21 11 | 4
sell: place < 0.5 | +4 -5 +10 +2 | +2.9 | -2.6 ±1.3 | 19 | 58 13 7 | 8
sell: place < 0.1 | +4 -1 +17 +3 | +5.6 | -0.1 ±1.3 | 17 | 58 17 7 | 2
sell: place < 0 | +5 -2 +15 +5 | +5.9 | +0.2 ±1.7 | 17 | 73 9 15 | 1
sell: place < 0.25 or under_top > 0.2 | +5 +8 +8 -6 | +3.6 | -1.9 ±1.9 | 18 | 55 12 5 | 15
sell: place < 0.25 or under_top > 0.3 | +8 +4 +11 +2 | +6.2 | +0.2 ±1.7 | 15 | 60 13 9 | 7
sell: place < 0.25 or gain < -0.15 | +6 0 +12 -1 | +4.3 | -1.5 ±0.9 | 15 | 58 10 11 | 4
sell: place < 0.25 or gain < -0.25 | +5 -1 +11 +3 | +4.5 | -1.3 ±0.9 | 16 | 60 15 10 | 3
sell: place < 0.25 or gain > 0.5 | +3 -3 +9 +3 | +3.0 | -2.3 ±1.4 | 19 | 55 17 14 | 11
sell: place < 0.25 or gain > 1 | +4 -1 +14 +3 | +4.9 | -0.7 ±1.2 | 18 | 52 19 9 | 7
sell: place < 0.25 or months_held >= 12 | +1 -1 +3 -4 | -0.1 | -5.1 ±1.9 | 20 | 59 14 5 | 21
sell: place < 0.4 and above_200 < 0.3 | +7 -3 +15 +4 | +5.6 | -0.3 ±0.8 | 17 | 60 12 9 | 4
sell: place < 0.25 or new_shares > 0.05 | +5 +1 +13 +3 | +5.2 | -0.5 ±0.3 | 17 | 58 19 10 | 4
stocks: 10; sector_max: 2 | +5 0 +14 -2 | +4.3 | -1.2 ±0.8 | 17 | 66 14 13 | 2
stocks: 15; sector_max: 3 | +6 -1 +13 +3 | +5.3 | -0.4 ±0.4 | 18 | 61 18 12 | 2
sector_max: 20 | +7 +1 +14 +3 | +6.3 | +0.4 ±0.7 | 18 | 61 16 9 | 3
sector_max: 2 | +3 -3 +9 +2 | +3.0 | -2.5 ±1.3 | 16 | 53 13 9 | 5
medium_max: 0 | +4 0 +10 +2 | +4.2 | -1.5 ±1.5 | 15 | 48 15 4 | 3
may_buy: place >= 0.5 and swing < 0.7 and medium == 1 | +5 -3 +10 -2 | +2.4 | -2.9 ±1.4 | 18 | 58 14 13 | 4
every: 3 | +5 -2 +14 +2 | +4.9 | -0.8 ±0.4 | 17 | 62 11 13 | 3
every: 6 | +6 -3 +15 0 | +4.3 | -1.3 ±0.4 | 17 | 60 16 14 | 3
every: 12; even: 12 | +5 -3 +14 +1 | +4.4 | -1.2 ±0.7 | 17 | 59 19 14 | 3
even: 0 | +8 -1 +12 -2 | +4.2 | -1.4 ±0.7 | 18 | 58 18 11 | 3
even: 1 | +6 -1 +14 +4 | +5.6 | -0.1 ±0.1 | 17 | 58 18 11 | 3
weight: 1/(0.2+swing) | +5 +1 +14 +2 | +5.4 | -0.4 ±0.7 | 16 | 58 18 11 | 3
weight: 0.1+size | +7 -1 +12 +3 | +5.4 | -0.4 ±0.5 | 17 | 58 18 11 | 3
weight: place | +5 -1 +14 +3 | +5.4 | -0.3 ±0.3 | 17 | 58 18 11 | 3
may_buy: place >= 0.5 and swing < 0.7 and above_200 > 0.5 | +5 0 +8 +1 | +3.5 | -2.0 ±1.0 | 17 | 59 12 4 | 3
may_buy: place >= 0.5 and swing < 0.7 and above_200 < 0.5 | +8 -2 +13 +1 | +4.9 | -0.9 ±0.8 | 17 | 62 18 13 | 3
may_buy: place >= 0.5 and swing < 0.7 and rise_1 < 0.3 | +5 -1 +11 0 | +3.8 | -1.8 ±0.8 | 17 | 58 17 10 | 4
may_buy: place >= 0.5 and swing < 0.7 and rise_12 > 0.5 | +5 +1 +10 +5 | +5.3 | -0.4 ±0.9 | 17 | 65 12 9 | 3
may_buy: place >= 0.5 and swing < 0.7 and rsi < 40 | +8 +1 +7 -3 | +3.4 | -2.3 ±1.4 | 16 | 62 17 6 | 4
may_buy: place >= 0.5 and swing < 0.7 and results_received > 0.5 | +6 -2 +10 -3 | +2.7 | -2.8 ±0.8 | 17 | 55 15 11 | 3
may_buy: place >= 0.5 and swing < 0.7 and grade_up > 0 | +7 0 +15 +3 | +6.2 | +0.4 ±0.4 | 16 | 57 16 12 | 3
may_buy: place >= 0.5 and swing < 0.7 and trend > 0 | +4 +2 +10 +4 | +4.9 | -0.8 ±0.8 | 17 | 60 14 7 | 3
may_buy: place >= 0.5 and swing < 0.7 and trend < 0 | +8 +1 +10 -5 | +3.4 | -2.2 ±1.1 | 16 | 61 15 10 | 4
may_buy: place >= 0.5 and swing < 0.7 and under_high > 0.15 | +10 0 +13 -3 | +4.9 | -1.0 ±1.2 | 16 | 59 11 11 | 4
may_buy: place >= 0.5 and swing < 0.7 and over_support < 0.05 | +5 -2 +10 -2 | +2.7 | -2.8 ±1.1 | 16 | 56 15 7 | 4
may_buy: place >= 0.5 and swing < 0.7 and under_resistance < 0.01 | +4 +1 +8 -5 | +2.0 | -3.4 ±1.4 | 17 | 56 13 10 | 3
sell: place < 0.25 or trend < -0.1 | +5 +9 +11 -5 | +4.6 | -1.1 ±1.9 | 17 | 56 6 5 | 16
sell: place < 0.25 or over_support < 0.005 | +5 0 +7 +2 | +3.3 | -2.2 ±1.8 | 19 | 51 8 6 | 17
sell: place < 0.25 or rsi > 75 | +2 -2 +12 -1 | +3.0 | -2.4 ±1.2 | 18 | 57 18 8 | 11
may_buy: place >= 0.5 and swing < 0.7 and not new_shares > 0.05 | +6 -1 +14 +4 | +5.7 | -0.1 ±0.1 | 17 | 58 18 11 | 3
invested: where(market_trend < 0, 0.5, 1) | +5 0 +12 +1 | +4.7 | -1.2 ±0.7 | 14 | 58 18 11 | 3
invested: where(market_trend < 0, 0, 1) | +5 +1 +9 -1 | +3.5 | -2.3 ±1.5 | 13 | 58 18 11 | 3
invested: where(market_fall > 0.1, 0.5, 1) | +6 -1 +11 +2 | +4.4 | -1.3 ±0.7 | 16 | 58 18 11 | 3
invested: where(vix > 25, 0.5, 1) | +6 -1 +5 +1 | +2.8 | -2.8 ±0.8 | 17 | 58 18 11 | 3
invested: where(breadth < 0.4, 0.5, 1) | +5 0 +9 +2 | +4.1 | -1.7 ±0.9 | 15 | 58 18 11 | 3
invested: where(curve < 0, 0.5, 1) | +6 -1 +15 +4 | +5.9 | +0.0 ±0.1 | 17 | 58 18 11 | 3

TABLE 4. THE ALGORITHMS OF THE FIRST ROUND
Each has a letter instead of its maker's name. What is not said is as in THE LIST. Measured from 84 beginnings, and THE LIST once more in the same way (table 3: from 16)
name | gain a year less the S&P 500 in the pairs A B C D | mean | more a year than THE LIST, and the standard error of that | deepest fall within a pair, mean of the four | of 100 purchases: gained, lost 20% or more, gained 50% or more | new ones in a year
THE LIST | +6 -1 +15 +2 | +5.5 | - | 17 | 60 17 10 | 3
K | +6 +3 +13 0 | +5.7 | -0.1 ±1.9 | 12 | 59 7 7 | 6
L | +13 0 +15 +3 | +7.7 | +2.0 ±2.5 | 16 | 74 4 14 | 2
M | +4 -5 +8 +1 | +2.0 | -3.2 ±2.0 | 16 | 52 17 8 | 3
N | +9 -2 +13 +2 | +5.5 | -0.2 ±2.4 | 13 | 57 13 11 | 6
O | +3 -6 +6 +8 | +2.9 | -2.3 ±2.5 | 16 | 55 11 10 | 5
P | +10 -4 +17 +2 | +6.5 | +0.9 ±2.6 | 17 | 56 9 8 | 1
What they are, in their makers' words (the 48 examples that some of them mention were a table of the first round):
K: Quality and Momentum. score: grade; may_buy: place >= 0.5 and swing < 0.7 and sector_rise > 0 and not new_shares > 0.05; sell: place < 0.25 or trend < -0.1; invested: where(market_trend < 0, 0.5, 1); stocks: 15; sector_max: 3; medium_max: 6; every: 3; even: 3. Why: Combines fundamental quality with positive sector momentum, avoids diluting or highly volatile stocks, and cuts exposure during individual or market downtrends.
L: Patient Quality and Value. score: grade + mean(cash_price, operating_price, sales_price, profit_price). Why: Across all 48 examples, sales_price above 80 occurs in seven ROSE, one FELL and three OTHER rows, but later today ranks miss some winners and retain serious losers. Tables 1–2 support combining business quality with valuation rather than requiring growth; retain Table 3's moderate volatility screen and patient holding rules, averaging valuation measures instead of trusting the single best backtest.
M: Cheap cash already rising. score: mean(cash_price, operating_price, payout); may_buy: place >= 0.6 and cash_price > 0.7 and rise_12 > 0.6 and swing < 0.7; sell: place < 0.3. Why: A stock that is cheap for its free cash and has already risen for a year is less likely to be cheap for a bad reason. The market has begun to see its worth but has not yet paid for it in full.
N: Quality at a fair price. score: mean(grade, sales_price); sell: place < 0.25 or under_top > 0.3. Why: Quality and a low price versus sales each held up in most learning years, and not overpaying for a sound business should travel; sell when the rank breaks or the price has fallen far from its high, which is where the large losses sat.
O: Value and Cash Flow. score: cash_price; may_buy: place >= 0.6 and rise_12 > 0.3 and swing < 0.7; sell: place < 0.3 or gain < -0.15; stocks: 15; medium_max: 6; every: 3; even: 3. Why: Targets companies that are cheap relative to free cash flow and are already in a steady uptrend, using strict stop-losses to prevent deep falls.
P: Good business at a low price. score: grade + mean(sales_price, operating_price, payout, research); may_buy: place >= 0.7 and swing < 0.7. Why: Profitable companies that are cheap by several measures at once and give money back to their owners tend to be underrated. Research is counted because it is booked as a cost although it builds future profit, and it did well in years when cheapness did not.

TABLE 5. ONE CHANGE AT A TIME IN EACH OF THEM
Gain a year less the S&P 500, mean of the four pairs, from 16 beginnings. Columns: as written | no limit on swing | swing < 0.5 | sell: place < 0.1 | sell: place < 0.25 | sell: place < 0.4 | sell: place < 0.5 | 10 stocks, 2 of a sector | 15 stocks, 3 of a sector | a look every 3 months | a look every 12 months | S&P 500 only | MidCap only
THE LIST | +5.8 | +4.5 | +3.8 | +5.6 | +5.8 | +3.0 | +2.9 | +4.3 | +5.3 | +4.9 | +4.4 | +4.2 | +2.4
K | +4.7 | +0.6 | +3.5 | +5.2 | +4.7 | +3.4 | +2.6 | +4.4 | +4.7 | +4.7 | +5.4 | +3.0 | +2.0
L | +8.1 | +9.8 | +6.0 | +8.3 | +8.1 | +7.6 | +6.2 | +8.6 | +8.2 | +8.2 | +7.7 | +7.9 | +0.2
M | +1.7 | +2.8 | +2.5 | +1.7 | +1.6 | +2.5 | +2.6 | +1.4 | +1.6 | +2.1 | +2.4 | +3.2 | +0.1
N | +5.7 | +7.6 | +6.2 | +6.3 | +5.7 | +5.0 | +5.5 | +6.8 | +5.9 | +5.0 | +6.7 | +6.4 | +2.2
O | +3.0 | +4.2 | +2.4 | +4.7 | +2.7 | +1.9 | +1.2 | +1.8 | +2.3 | +3.0 | +3.8 | +1.6 | +1.2
P | +6.3 | +6.7 | +4.8 | +7.7 | +6.3 | +8.3 | +7.8 | +7.2 | +6.5 | +6.5 | +7.0 | +8.8 | +0.6

TABLE 6. VOTES
The first algorithms of the four makers (K, L, N, P) put together by the rule that will make the joint one out of your last ones: of two both must agree, of three two, of four three. Columns and beginnings as in table 4
K+L | +10 0 +13 +2 | +6.3 | +0.6 ±2.3 | 15 | 72 7 13 | 2
K+N | +9 +3 +13 -1 | +5.9 | +0.2 ±2.4 | 12 | 64 10 12 | 5
K+P | +8 -1 +14 +7 | +7.1 | +1.2 ±2.3 | 15 | 59 13 9 | 2
L+N | +12 0 +16 +3 | +7.9 | +2.2 ±2.4 | 16 | 75 4 9 | 1
L+P | +13 -1 +16 +4 | +7.8 | +2.1 ±2.5 | 17 | 70 7 18 | 2
N+P | +11 0 +18 +5 | +8.6 | +2.8 ±2.8 | 16 | 74 3 21 | 1
K+L+N | +11 0 +13 0 | +5.9 | +0.2 ±2.4 | 13 | 65 9 10 | 6
K+L+P | +12 0 +15 +4 | +7.5 | +1.7 ±2.3 | 15 | 71 8 16 | 2
K+N+P | +9 +1 +13 -2 | +5.2 | -0.5 ±2.4 | 13 | 64 9 12 | 6
L+N+P | +13 0 +17 +2 | +8.2 | +2.4 ±2.5 | 16 | 68 6 18 | 2
K+L+N+P | +12 -1 +16 +3 | +7.6 | +1.8 ±2.3 | 15 | 66 6 13 | 2

TABLE 7. TWO FIGURES AT A TIME
score = mean(a, b), with may_buy and sell of THE LIST: gain a year less the S&P 500, mean of the four pairs, from 6 beginnings. 1-a is the least of a. grade_up is added, not averaged. Columns in the order of the rows; where a figure meets itself it stands alone
name | with each of the 25 | mean with the 24 others
grade | +6 +5 +5 +4 +4 +4 +6 +5 +5 +3 +6 +6 +7 +8 +4 +4 +5 +4 +5 +3 +4 +4 +6 +2 +4 | +4.8
cash_profit | +5 0 +3 +3 +1 +1 -1 0 +2 -1 +4 +3 +6 +7 +3 +2 +5 +1 +1 -2 0 +2 +1 +1 +2 | +2.0
profit_equity | +5 +3 +2 0 +1 +1 -2 0 +2 +3 +5 +3 +2 +7 +3 +1 +5 +2 +2 -3 0 +1 -1 -1 +4 | +1.8
gross_profit | +4 +3 0 0 0 +3 -3 -2 -3 -1 +3 +1 +3 +7 +1 +4 +4 +2 +1 -3 -2 0 0 -1 -1 | +0.7
net_margin | +4 +1 +1 0 +1 0 -2 -2 +2 +1 +3 +1 -1 +1 +2 +3 +4 +2 -1 -1 0 0 0 0 +1 | +0.8
sales_assets | +4 +1 +1 +3 0 +6 +1 +1 +4 +3 +6 +6 +7 +6 +2 -1 +7 +1 0 +1 +1 +2 +1 +2 0 | +2.4
growth_low | +6 -1 -2 -3 -2 +1 -3 -3 -3 +1 0 -2 -3 +4 +2 +2 +4 -1 0 -5 -4 -2 -3 0 -1 | -0.6
growth | +5 0 0 -2 -2 +1 -3 -3 -6 0 +1 +1 -2 +6 +2 +3 +2 +1 -1 -6 -5 -3 -2 0 +1 | -0.5
profit_up | +5 +2 +2 -3 +2 +4 -3 -6 -1 0 +2 +3 +2 +6 0 +5 +3 0 +1 -7 -3 -1 -4 +2 +2 | +0.4
grade_up | +3 -1 +3 -1 +1 +3 +1 0 0 +1 +5 +5 +1 +8 +2 +4 +2 +2 +3 +1 -1 0 -1 +1 +4 | +1.8
cash_price | +6 +4 +5 +3 +3 +6 0 +1 +2 +5 +4 +7 +7 +10 +2 +2 +7 +2 +4 +1 +2 +1 0 0 +2 | +3.5
operating_price | +6 +3 +3 +1 +1 +6 -2 +1 +3 +5 +7 +5 +3 +9 +2 +3 +3 +2 +6 +1 0 +2 +2 +1 +5 | +3.0
profit_price | +7 +6 +2 +3 -1 +7 -3 -2 +2 +1 +7 +3 +3 +6 +5 +3 +7 +4 +4 +1 +1 +2 +2 +1 +3 | +3.0
sales_price | +8 +7 +7 +7 +1 +6 +4 +6 +6 +8 +10 +9 +6 +6 +6 -1 +9 +5 +4 +3 +5 +4 +4 +5 +4 | +5.5
payout | +4 +3 +3 +1 +2 +2 +2 +2 0 +2 +2 +2 +5 +6 +3 +3 +3 +3 +3 0 +3 +1 +2 +2 +2 | +2.5
research | +4 +2 +1 +4 +3 -1 +2 +3 +5 +4 +2 +3 +3 -1 +3 +6 +7 +7 +4 +2 +2 +1 +3 +2 +6 | +3.0
1-share_growth | +5 +5 +5 +4 +4 +7 +4 +2 +3 +2 +7 +3 +7 +9 +3 +7 +3 +3 +3 +2 +5 +3 +2 +1 +3 | +4.1
1-asset_growth | +4 +1 +2 +2 +2 +1 -1 +1 0 +2 +2 +2 +4 +5 +3 +7 +3 +3 +2 0 +1 +1 -2 +1 +2 | +1.9
1-debt | +5 +1 +2 +1 -1 0 0 -1 +1 +3 +4 +6 +4 +4 +3 +4 +3 +2 0 -2 0 +1 +1 -1 0 | +1.6
rise_12 | +3 -2 -3 -3 -1 +1 -5 -6 -7 +1 +1 +1 +1 +3 0 +2 +2 0 -2 -2 -3 -3 -4 +3 0 | -0.9
rise_6 | +4 0 0 -2 0 +1 -4 -5 -3 -1 +2 0 +1 +5 +3 +2 +5 +1 0 -3 -1 -1 -1 +1 0 | +0.2
near_high | +4 +2 +1 0 0 +2 -2 -3 -1 0 +1 +2 +2 +4 +1 +1 +3 +1 +1 -3 -1 +1 -1 +1 0 | +0.6
sector_rise | +6 +1 -1 0 0 +1 -3 -2 -4 -1 0 +2 +2 +4 +2 +3 +2 -2 +1 -4 -1 -1 0 -1 0 | +0.2
1-swing | +2 +1 -1 -1 0 +2 0 0 +2 +1 0 +1 +1 +5 +2 +2 +1 +1 -1 +3 +1 +1 -1 +1 +1 | +0.9
size | +4 +2 +4 -1 +1 0 -1 +1 +2 +4 +2 +5 +3 +4 +2 +6 +3 +2 0 0 0 0 0 +1 -1 | +1.9

TABLE 8. WHAT BECAME OF THE PURCHASES
700 purchases of the algorithms of table 4 and of THE LIST (the same company in the same month counts once), a year after the purchase, or at the end of the pair, half a year at the least. They are cut into thirds by what was known on the evening of the purchase: the third with the least of it | the middle | the most. In each third three numbers: average gain less the average of its index | of 100 how many lost 20% or more | of 100 how many gained 30% or more. All together: +4.2 11 25
grade | +5.0 10 26 | +1.6 17 24 | +6.0 7 25
cash_profit | +4.8 11 25 | +1.9 16 27 | +6.3 8 24
growth_low | +5.5 12 26 | +5.3 9 24 | +1.8 12 25
cash_price | +4.3 13 26 | +3.8 11 24 | +5.6 11 26
sales_price | +3.6 11 21 | +1.0 16 24 | +8.3 8 31
share_growth | +5.8 8 25 | +5.2 10 29 | +1.7 15 21
debt | +2.0 16 20 | +7.2 10 27 | +5.3 8 32
asset_growth | +1.3 15 21 | +6.3 8 26 | +4.3 11 27
research | +6.3 8 26 | +1.8 16 25 | +4.6 9 25
rise_12 | +3.9 11 30 | +5.0 10 27 | +4.0 12 19
rise_1 | +5.1 16 28 | +4.8 7 27 | +2.7 10 20
near_high | +5.2 12 31 | +4.9 13 27 | +2.5 9 17
above_200 | +7.4 11 35 | +2.7 10 23 | +2.5 13 17
swing | +3.9 7 25 | +4.8 8 24 | +3.9 19 27
own_swing | +4.1 8 23 | +6.5 12 27 | +2.0 13 25
beta | +2.1 10 23 | +5.6 10 28 | +4.9 14 25
size | +0.9 17 26 | +7.1 7 30 | +4.7 9 20
sector_rise | +4.9 7 27 | +2.4 16 25 | +5.6 11 23
grade_up | +5.9 13 28 | +5.9 9 30 | -0.2 11 17
results_received | +6.5 10 31 | +2.0 14 21 | +4.7 9 24
new_shares | +7.1 9 26 | +3.0 11 25 | +2.5 13 24
market_trend | +3.4 14 25 | +4.6 9 27 | +4.7 11 24
vix | +3.4 10 25 | +3.7 12 23 | +5.5 12 27""",
}
