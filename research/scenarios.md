# Refill: pitch scenarios and synthetic-data spec

Revised on the night of 19 to 20 December 2026 · Prepared by Claude for Doniyor · research only: no code or data was changed, and no Delever tool was called

## Summary

**What changed in this version.** You asked for more scenarios that can happen in real life, not for skills. Twelve were added (ids 12 to 23). All 23 are now ranked in one list, and each has the same short card in section A. The data spec (section E) is on hold until you choose.

**One idea ties them together.** When a guest goes quiet or changes, the agent looks in three places before it spends anything:

| The agent asks | It finds | Scenarios |
|---|---|---|
| Did he go to a rival? | The same dish elsewhere, for less, faster, or on promo | Your three (1, 2, 3), and 7 to 11, 18, 19 |
| Did his life change? | He moved home, went home for the break, is fasting, is hosting friends | 12, 13, 14, 15, 21, 22, 23 |
| Did the restaurant change something? | His dish ran out, the price went up, a rival opened next door | 16, 17, 20, 4 |

Each answer leads to a different personal offer, and sometimes to no discount at all.

**All scenarios, ranked.** "Data" says whether one restaurant's orders are enough (1) or several restaurants are needed (N).

| Rank | # | Scenario | One-line story | Why it is striking | Data |
|---|---|---|---|---|---|
| 1 | 1 | **Price switch** (yours) | He stopped here and orders the same lavash from a rival for 3,000 UZS less | The discount equals the reason he left: 4,000 UZS, not a blanket 8,000 | N |
| 2 | 2 | **Taste match** (yours) | She orders plov from two restaurants; a third one nearby has never seen her | A new guest who already has the habit. Only a network can find her | N |
| 3 | 3 | **Quiet here, active elsewhere** (yours) | One of his three usual restaurants is overdue; the other two are not | Tells the owner which silent guests are worth money | N |
| 4 | 12 | **Moved, not left** (new) | Her last order travelled 9 km; then silence. She moved home | The cheapest win-back there is: "we deliver to your new address" | 1, better with N |
| 5 | 16 | **The dish that vanished** (new) | Her Friday dish was on the stop list three weeks running; she went to a rival | Ties a kitchen fault to lost guests and money | 1, better with N |
| 6 | 14 | **The big table** (new) | Once a month he hosts eight friends; the next gathering is due this Saturday | One such order is worth five. A local custom no foreign CRM knows | 1 |
| 7 | 21 | **Away, not gone** (new) | A student vanishes in late December; he is at his parents' until exams | The agent knows when not to spend. The break starts on 21 December | 1 or N |
| 8 | 13 | **Ramadan clock** (new) | His weekday lunch stops on day one of Ramadan; a larger evening order appears | No lunch discount at noon to a fasting man. Seven weeks away | 1 |
| 9 | 17 | **Price shield** (new) | You raise a price; one regular starts dropping the fries, then every second order | The owner raises prices and keeps the guests who would leave | 1, better with N |
| 10 | 18 | **Welcome the switcher** (new) | A first-time guest who is a three-times-a-week regular at a rival | The owner learns who walked in | N |
| 11 | 19 | **Split dinner** (new) | Every Friday she places two orders ten minutes apart at two restaurants | The agent sees the dinner, not the order | N |
| 12 | 22 | **Match night** (new) | He ordered for six on every Uzbekistan match in June; the Asian Cup starts in January | The agent remembers who hosted the match | 1 |
| 13 | 7 | Dish switch | He still orders here, but his lavash now comes from a rival | The most common form of your main scenario | N |
| 14 | 20 | **A rival opened next door** (new) | Forty neighbours slow down in the same weeks | Defend one neighbourhood, not the whole city | 1, better with N |
| 15 | 9 | Share slip | 4 of his 5 orders were yours; now 2 of 5 | Catches him while he is still a guest | N |
| 16 | 10 | Promo raid | He tried a rival during its 1+1 week | Shows who not to pay: most come back by themselves | N |
| 17 | 23 | **Children at home** (new) | When school is out, the household orders weekday lunches | Four extra weeks of lunches, from a date and not a discount | 1 |
| 18 | 15 | **Payday rhythm** (new) | Big orders after payday, the cheapest item before it | One guest, two different offers in a month. Evidence is mixed | 1 |
| 19 | 8 | Speed switch | A rival reaches him in 34 minutes, you in 62 | The offer is delivery, and the owner learns which branch is slow | N |
| 20 | 11 | Trade-down | His check fell everywhere | An item at his new price, with no discount | N |
| 21 to 23 | 4, 5, 6 | Bad order; aggregator to own channel; lapsed guests | Written earlier | One restaurant is enough | 1 |

**My top five to generate data for: 1, 2, 3, 12 and 16.** Your three, plus one from each of the other two questions. Reserve: 14 (the big table) and 21 (away, not gone).

Findings to keep in mind:

- **Four scenarios have a date in the next eight weeks** (calendar in section A): the winter break starts on 21 December, New Year pre-orders close on 29 and 30 December, Uzbekistan plays at the Asian Cup from 8 January, and Ramadan is expected from about 8 February.
- **A discount is not always the answer.** In the one field experiment that tested replies to a stock-out, a discount was the least profitable one. For a guest who moved, the offer is information.
- **MaxWay is not the expensive one.** It is cheaper than Evos on every item compared; only Oqtepa Lavash is cheaper, by 1,000 to 3,000 UZS (section C). So for many switched guests price is not the reason, and the agent has to check the other reasons too.
- **Which rivals the network sees is Delever's to say** (section B). Section D lists the rules the cross-restaurant route has to meet.

The open questions are in section F.

---
## A. The scenarios

Every scenario is one move the agent makes without being asked: it notices something in one guest's orders, works out the reason, and prepares one personal offer inside the manager's budget. The result is measured against a control group.

How to read the cards:

- The guests in the stories are invented.
- The numbers before the names are ids, not ranks. The ranking is in the summary.
- A dagger (†) marks a fact seen only in a search summary: the page itself was not opened. Check it before it goes on a slide.
- Scenarios 1 to 11 have longer notes (measurement, risks, Delever fields) in the appendix at the end.

### The next 90 days in Tashkent

Seven scenarios are tied to a date. These are the dates ahead of the pitch.

| When | What happens | Scenario |
|---|---|---|
| 21 December to 17 January | Winter break for schools, colleges and universities: 28 days, extended on 16 December from the planned 28 December to 10 January. Students get discounted rail and air tickets from 18 December to 20 January ([spot.uz](https://www.spot.uz/ru/2026/12/17/winter-holidays/)) | 21, 23 |
| 29 and 30 December | Restaurants close New Year pre-orders; on the 31st they deliver in fixed windows ([afisha.uz](https://www.afisha.uz/ru/restaurants/2026/12/17/restaurants-new-year)). Days off: 31 December to 3 January ([aviasales.uz](https://www.aviasales.uz/yolovchi/article/kak-otdyhaem-v-2027)) | 14 |
| 8, 12 and 17 January | Uzbekistan's group matches at the Asian Cup: 21:30, 18:30 and 18:30 Tashkent time ([kun.uz](https://kun.uz/en/news/2026/10/26/uzbekistan-to-open-2027-asian-cup-campaign-against-jordan-on-january-8-58034)). Another site gives 13 January for the second match†: check the AFC schedule | 22 |
| From 20 January | University exams: universities were advised to hold them after the break ([spot.uz](https://www.spot.uz/ru/2026/12/17/winter-holidays/)) | 21 |
| About 8 February to 9 March | Ramadan (the official dates come from the Muslim Board nearer the time)†. Sunset in Tashkent moves from 17:47 to about 18:20 ([timeanddate](https://www.timeanddate.com/sun/uzbekistan/tashkent?month=2&year=2027)) | 13 |
| 9 or 10 March | Ramazon hayit, with a long weekend from 6 March ([aviasales.uz](https://www.aviasales.uz/yolovchi/article/kak-otdyhaem-v-2027)) | 14 |
| 21 March | Navruz | 14 |

### Question 1: did he go to a rival?

#### 1. Price switch (yours, the main one)

| | |
|---|---|
| **Story** | Aziz ordered a large lavash from you every five days for three months. Three weeks ago he stopped. In the network he now orders lavash from a rival, where it costs 3,000 UZS less. |
| **Why it is real** | The same lavash costs 37,000 to 45,000 UZS at four Tashkent chains (section C). Beef is up 17% in a year ([spot.uz](https://www.spot.uz/ru/2026/12/07/prices-nov26/)), so menu prices keep moving. Guests use about 20 chains a year ([Circana, via PMQ](https://www.pmq.com/restaurant-traffic-from-loyalty-programs-doubled-over-the-past-five-years-study-shows/)). |
| **What the agent notices** | His rhythm broke here, and the same dish family appears elsewhere at a lower price. |
| **Personal offer** | A code that puts his lavash 1,000 UZS under the rival's price: about 4,000 UZS, where a blanket 20% costs 8,000. If he is still silent after 7 days, one deeper step, inside the manager's budget and above the margin floor; then stop. If the rival has since become dearer, the message says so and carries no discount. |
| **Why it is striking** | The discount equals the reason he left. Size matters: at Rostic's a 50-point offer returned no more guests than no offer, 100 points returned 2.2 times as many, and 150 points 4.4 times ([Mindbox](https://mindbox.ru/journal/cases/rostics/), control group, published by the vendor). |
| **Data** | Several restaurants. |

#### 2. Taste match (yours)

| | |
|---|---|
| **Story** | Dilnoza orders plov every Thursday: one week from one plov house, the next week from another. A third plov house, 2 km from her, has never seen her. |
| **Why it is real** | Plov is a regular social meal in Tashkent ([anhor.uz](https://anhor.uz/ru/columnists/uzbekskiy-muzhskoy-klub-ili-poydeshy-na-plov))†. One restaurant group already does this between its own brands: a guest of one brand gets a personal discount at a nearby restaurant of another ([TanukiFamily, via retail.ru](https://www.retail.ru/cases/kak-tanukifamily-perezapustili-programmu-vzaimnosti-i-uvelichili-sredniy-chek-klientov-na-30/), no number published). |
| **What the agent notices** | The same dish family from two restaurants on a steady rhythm, and never from a third that delivers to her. |
| **Personal offer** | A first-order code from the third restaurant on its signature plov, sent on Thursday morning. |
| **Why it is striking** | A new guest who already has the habit. No single restaurant can find her; the network can. |
| **Data** | Several restaurants, and her consent (section D). |

#### 3. Quiet here, active elsewhere (yours)

| | |
|---|---|
| **Story** | Bobur rotates three restaurants: burgers, plov, pizza. His pizza order is three weeks overdue. The other two go on as usual. |
| **Why it is real** | "Late" is personal. A US chain sent an offer to guests who missed a visit by their own rhythm, and they came back at nearly twice the rate of the no-offer group ([Paytronix](https://www.paytronix.com/resources/case-studies/primanti-bros-drives-double-digit-lift-in-visits-and-spend-with-ai), vendor case). A fixed "no order in N days" rule made another chain send win-back offers to hundreds of thousands of guests who were still active ([Bikky](https://bikky.com/blog/reducing-churn-and-the-power-of-personalization)). |
| **What the agent notices** | One of his usual restaurants is overdue by his own rhythm, and he is still ordering from the others. So he is in town, and he is hungry. |
| **Personal offer** | His usual dish, an hour before his usual time. A reminder first; a small code only if he stays silent. A guest who is quiet everywhere gets nothing (scenario 21). |
| **Why it is striking** | It tells the owner which silent guests are worth money, and which are not. |
| **Data** | Several restaurants. |

#### 18. Welcome the switcher (new)

| | |
|---|---|
| **Story** | Jamshid's first order with you arrives during your 1+1 week. To you he is a stranger. In the network he has ordered three times a week from a rival for a year. |
| **Why it is real** | Chains work hard on the order after the first one. A free dish for a reorder within 7 days added 3.6% orders against a control group ([Mnogo Lososya](https://mindbox.ru/journal/cases/mnogolososya/)). A free pizza instead of free potato wedges, the day after the first order, brought 8 times the orders ([Pizzaman](https://mindbox.ru/journal/cases/pizzaman-mindbox-ai/), split test). Both are published by the vendor. No reliable figure was found for how many first-time guests never return. |
| **What the agent notices** | A first order here from someone with a long history elsewhere. It also knows his usual dish and his usual hour. |
| **Personal offer** | A second-order code on his usual dish, at his usual hour, within 5 days. A truly new guest gets the ordinary welcome. |
| **Why it is striking** | The owner learns who walked in. The welcome budget goes to people who order often, not to one-time coupon users. |
| **Data** | Several restaurants. |

#### 19. Split dinner (new)

| | |
|---|---|
| **Story** | Every Friday at 19:30 Nodira places two orders ten minutes apart: plov for the adults from one restaurant, burgers for the children from yours. Two delivery fees, two couriers. |
| **Why it is real** | 58% of delivery users use two or more apps ([CivicScience 2023](https://civicscience.com/doordash-leads-among-food-delivery-apps-partnership-with-roku-holds-potential/), US). A reward for adding a missing item raised the number of items per check by 12% against a control group ([Rostic's](https://mindbox.ru/journal/cases/promo-rostics/), published by the vendor). No source was found on double orders themselves: this one is an observation to test. |
| **What the agent notices** | Pairs of orders from one person within 30 minutes at two restaurants, on the same evening each week. |
| **Personal offer** | From the restaurant that can cover both halves: "Friday family set, one delivery", priced below the two orders together. |
| **Why it is striking** | The agent sees the dinner, not the order. The check grows with no new guest. |
| **Data** | Several restaurants. |

#### Five more of this kind, written earlier

| # | Scenario | Story | Personal offer |
|---|---|---|---|
| 7 | Dish switch | He still orders burgers from you; the lavash he used to add now comes from a rival | That dish as an add-on, at the matched price |
| 9 | Share slip | 4 of his 5 orders were yours; now 2 of 5 | A reward on his second order within 14 days |
| 10 | Promo raid | He tried a rival during its 1+1 week | Nothing, unless he orders there again at full price |
| 8 | Speed switch | A rival reaches him in 34 minutes, you in 62. Yandex says 3 minutes less cooking time gives up to 15% more orders ([spot.uz](https://www.spot.uz/ru/2026/08/10/yandex-go/), paid placement) | Free delivery or a timed pre-order, no price cut |
| 11 | Trade-down | His check fell at every restaurant, and he moved to a cheaper place | An item in his new price range, no discount |

### Question 2: did his life change?

#### 12. Moved, not left (new)

| | |
|---|---|
| **Story** | Kamola ordered twice a week to an address 1.5 km from one of your branches. Her last order travelled 9 km and took 75 minutes. Then silence. She moved to a new flat. Another of your branches is 2 km from it and has never served her. A rival near her new home already has. |
| **Why it is real** | Tashkent finished 151 apartment blocks with over 11,000 flats in the first half of 2026 ([podrobno.uz](https://podrobno.uz/cat/economic/v-tashkente-za-polgoda-postroili-bolee-150-mnogokvartirnykh-domov/))†. New Tashkent expects its first residents in spring 2027 ([daryo.uz](https://daryo.uz/en/2026/11/30/new-tashkent-expects-first-residents-in-spring-2027-as-15-000-apartments-near-completion/))†. A move resets habits: people who move close 60% of the gap to their new area's brand choices at once ([Bronnenberg, Dubé and Gentzkow 2012](https://www.nber.org/papers/w16267), US groceries). |
| **What the agent notices** | The delivery distance of her orders jumps (`delivery_distance_km`). One slow last order, then nothing. In the network her orders now come from another district. |
| **Personal offer** | "We deliver to your new address in 30 minutes", with free delivery on the first order. No discount on the dish. If no branch reaches her, or she is in another city, there is no offer and she leaves the win-back list. |
| **Why it is striking** | She did not leave you: she moved. One dot moves on a map. The offer is information, the cheapest win-back there is. |
| **Data** | One restaurant shows the clue; several confirm it. |

#### 21. Away, not gone (new)

| | |
|---|---|
| **Story** | Sardor, a student, orders around midnight three times a week. Late in December he vanishes. An ordinary win-back rule sends him three discounts in January. He is at his parents' home until exams. |
| **Why it is real** | This winter's break runs from 21 December to 17 January, for schools, colleges and universities. Students get discounted rail and air tickets from 18 December to 20 January, and universities were advised to hold exams from 20 January ([spot.uz](https://www.spot.uz/ru/2026/12/17/winter-holidays/)). Tashkent city has 189,147 university students ([talimxabarlari.uz](https://talimxabarlari.uz/ru-uz/80851/)). |
| **What the agent notices** | He stopped in the same week as many guests like him: late-night orders, an address near a campus, the same gap a year ago. In the network he orders in another city, or nowhere. |
| **Personal offer** | Nothing while he is away. A "welcome back" code in the week of 18 January, on his usual late order. |
| **Why it is striking** | The agent knows when not to spend. The break starts on 21 December, the day after the checkpoint. |
| **Data** | One restaurant with a year of history, or several. |

#### 14. The big table (new)

| | |
|---|---|
| **Story** | Once a month Rustam hosts his "gap": eight friends, twelve lavash and three large sets, about 280,000 UZS, always on a Saturday. Between gatherings he orders small. The next one is due this Saturday. In the network his small orders are yours; his big ones go to a rival. |
| **Why it is real** | "Gap" (gashtak) is a long-standing custom: a fixed circle of friends, classmates or relatives meets regularly, at each member's home in turn ([Hiwatari](https://src-h.slav.hokudai.ac.jp/publictn/acta/25/hiwatari.pdf))†. Saturday is the busiest delivery day ([Uzum Tezkor, via Kursiv](https://uz.kursiv.media/uz/2024-05-21/o%ca%bbzbekistonliklar-uzum-tezkordan-eng-ko%ca%bbp-qaysi-taomga-buyurtma-bergan/)). Tashkent restaurants already sell New Year tables by pre-order, with deadlines on 29 and 30 December ([afisha.uz](https://www.afisha.uz/ru/restaurants/2026/12/17/restaurants-new-year)). No source says how often a gap is served by ordered food. |
| **What the agent notices** | Two rhythms in one guest: a small order every week and a big one about every 30 days. The next big one is due. |
| **Personal offer** | Midweek: "Order for 8 or more by Friday: 15,000 UZS off and a guaranteed delivery time." For New Year, the same offer goes to guests who ordered a big table last 31 December. |
| **Why it is striking** | One such order is worth five ordinary ones, and the agent predicts it instead of waiting for it. It is a local custom that no foreign CRM knows. |
| **Data** | One restaurant. Several show the guests whose big orders go elsewhere. |

#### 13. Ramadan clock (new)

| | |
|---|---|
| **Story** | Jasur orders lunch at 13:00 every weekday. On the first day of Ramadan the lunches stop. From the third day he orders at 17:10, for four people. An ordinary tool sees a lost lunch guest and sends a lunch discount at noon to a man who is fasting. |
| **Why it is real** | Ramadan 2027 is expected from about 8 February to 9 March†. In the UAE the hour before iftar carries the highest average check of the year, and evening revenue rises 30 to 40%, while the total number of orders falls ([Syrve, via Zawya](https://www.zawya.com/en/press-release/companies-news/uae-restaurant-evening-revenue-surges-up-to-40-during-ramadan-gxin6eo4))†. Food orders in the hours before dawn rise 36% ([Careem](https://blog.careem.com/posts/ramadan-trends-2025)). No such numbers are published for Uzbekistan. |
| **What the agent notices** | His lunch habit stops on day one, and a larger evening order appears. Other guests keep their lunch, and must not be treated the same way. |
| **Personal offer** | A set for breaking the fast, ordered by 16:00 and delivered 15 minutes before sunset, at one price for the whole month. No messages at noon. Guests who still order lunch keep their lunch offers. |
| **Why it is striking** | Local and respectful: the agent reads the calendar and the person. It starts seven weeks after the pitch. |
| **Data** | One restaurant. |

#### 22. Match night (new)

| | |
|---|---|
| **Story** | In June, on each night Uzbekistan played at the World Cup, Bekzod ordered for six. He has not ordered that big since. The Asian Cup starts in January. |
| **Why it is real** | Uzbekistan plays on 8, 12 and 17 January ([kun.uz](https://kun.uz/en/news/2026/10/26/uzbekistan-to-open-2027-asian-cup-campaign-against-jordan-on-january-8-58034)). During the World Cup, Evos sold match combos of 3 and 5 lavash ([afisha.uz](https://www.afisha.uz/ru/restaurants/2026/06/27/evos)). Uber Eats reports 19% more orders on Super Bowl Sunday than on an average January day ([Uber](https://www.uber.com/blog/your-brands-next-big-play-super-bowl-with-uber))†. No delivery numbers were published for the World Cup in Uzbekistan. |
| **What the agent notices** | Big orders on match dates, and only on match dates. |
| **Personal offer** | A match set ordered ahead and delivered 20 minutes before kick-off. The message goes out the day before each match. |
| **Why it is striking** | Evos sold match combos to everyone. The agent sends them to the people who hosted last time. The first match is 19 days after the pitch. |
| **Data** | One restaurant. |

#### 23. Children at home (new)

| | |
|---|---|
| **Story** | When school is out, Gulnora's household orders lunch on weekdays. In term time it orders only at weekends. This winter the break is four weeks long. |
| **Why it is real** | The break runs from 21 December to 17 January: 28 days, twice the planned length ([spot.uz](https://www.spot.uz/ru/2026/12/17/winter-holidays/)). The autumn break was 4 to 9 November ([infoedu.uz](https://infoedu.uz/2026-2027-oquv-yili-uchun-oquv-kalendari)), so the pattern can be checked in fresh data. No source was found on how family orders change in school breaks. |
| **What the agent notices** | Weekday daytime orders that appeared only in past school breaks. |
| **Personal offer** | A weekday children's lunch combo for the weeks of the break. It ends when school starts. |
| **Why it is striking** | Four extra weeks of lunches, earned by knowing a date and not by cutting a price. |
| **Data** | One restaurant. |

#### 15. Payday rhythm (new)

| | |
|---|---|
| **Story** | Sherzod orders combos with extras around the 5th and the 20th of the month. In the days before, he orders the cheapest item or nothing. |
| **Why it is real** | By the Labour Code wages are paid at least twice a month ([buxgalter.uz](https://buxgalter.uz/publish/doc/text162222_mojno_li_vyplachivat_zarplatu_raz_v_mesyac_pri_soglasii_rabotnika))†. The evidence is mixed. In Iceland people spend 40 to 60% more on payday, in every category ([Olafsson and Pagel](https://huntsman.usu.edu/qsps/files/documents/2016papers/Pagel.pdf)). In US data fast-food spending stays level through the month ([Gelman et al.](https://www.sciencedaily.com/releases/2014/07/140710141549.htm)). No data exists for Uzbekistan, so the agent checks each guest's own cycle. |
| **What the agent notices** | His check and his rhythm follow a two-week cycle. |
| **Personal offer** | Lean days: a small code on his usual dish. Pay days: no discount, only a suggestion of a bigger set. |
| **Why it is striking** | One guest, two different offers in a month. The discount goes only to the days he needs it. |
| **Data** | One restaurant. |

### Question 3: did the restaurant change something?

#### 16. The dish that vanished (new)

| | |
|---|---|
| **Story** | Malika orders chicken shashlik every Friday evening. Three Fridays in a row it was on the stop list at her branch by 19:00. On the third Friday she ordered it from a rival. She has not been back. |
| **Why it is real** | The stop list is a daily tool in Delever. In a field experiment with 22,291 customers, an order for an item that was out of stock ended in a sale 62% of the time, against 86% for an item in stock. The rest of the basket suffered too (71% against 83%), and later orders fell ([Anderson, Fitzsimons and Simester 2006](https://www.kellogg.northwestern.edu/faculty/anderson_e/htm/personalpage_files/Papers/Measuring_and_Mitigating_the_Costs_of_Stockouts.pdf), US mail order). |
| **What the agent notices** | The hours her dish was off, set against her usual time: no order from her on those evenings, and the same dish family ordered elsewhere. |
| **Personal offer** | "Your shashlik is back. Order by 17:00 on Friday and we keep a portion for you." A small code comes only as a second step: in the same experiment a discount was the least profitable reply to a stock-out. |
| **Why it is striking** | It ties a kitchen fault to lost guests and money: "this branch ran out on three Fridays, and 120 regulars went quiet". The owner fixes the cause; the agent brings back the guests. |
| **Data** | One restaurant for the cause. Refill has to save the stop list at every sync, because Delever shows only what is off now. Several restaurants show where she went. The same works when a dish leaves the menu for good. |

#### 17. Price shield (new)

| | |
|---|---|
| **Story** | You raise the burger from 36,000 to 39,000 UZS. Most regulars do not react. Otabek, who also buys burgers from a rival, first drops the fries, then every second order. |
| **Why it is real** | Beef is up 17.3% and mutton 19.4% in a year, against 5.9% for food overall ([spot.uz](https://www.spot.uz/ru/2026/12/07/prices-nov26/)), so price rises are coming. In the US, quick-service visits fell 4.5% in a month when prices were up 4.4% ([RMS, via QSR Magazine](https://www.qsrmagazine.com/story/quick-service-restaurant-sales-faced-a-chilly-january/))†: a correlation, not a test. No study of a personal "old price" was found; this would be Refill's own test. |
| **What the agent notices** | After the date of the price change his basket shrinks or his rhythm slows. He has an alternative (he orders elsewhere), and he uses discounts. |
| **Personal offer** | "Your old price for 30 more days", only for the guests who react. Everyone else pays the new price. |
| **Why it is striking** | The owner raises prices and keeps the guests who would leave. It is the opposite of rolling the price back for everyone. |
| **Data** | One restaurant. Several show who has an alternative. |

#### 20. A rival opened next door (new)

| | |
|---|---|
| **Story** | In October a rival opened 600 m from Farrukh's building. His weekly order became one every two weeks. So did the orders of forty neighbours. |
| **Why it is real** | Chains keep opening: Oqtepa Lavash reached 100 restaurants in May 2026 ([afisha.uz](https://www.afisha.uz/ru/restaurants/2026/05/25/oqtepa-lavash), paid placement), and KFC grew 36% in 2025 and passed Evos in revenue ([anhor.uz](https://anhor.uz/ru/news/na-rynke)). A dark-kitchen chain messages the customers nearby when one of its own kitchens opens ([Mnogo Lososya](https://mindbox.ru/journal/cases/mnogolososya/), no number published). |
| **What the agent notices** | A cluster of guests in one neighbourhood slows down in the same weeks. In the network a new branch takes its first orders there. |
| **Personal offer** | Personal codes for the slowing guests within 1.5 km of the new branch, for four weeks. The rest of the city gets nothing. |
| **Why it is striking** | Defend one neighbourhood, not the whole city. It is a moment for a map. |
| **Data** | One restaurant sees the cluster; several name the cause. |

#### Written earlier, one restaurant's data

| # | Scenario | Story | Personal offer |
|---|---|---|---|
| 4 | Bad order, then silence | His last order came 95 minutes late, and he has not ordered since | An apology with a small credit, sent at once |
| 5 | Aggregator to own channel | She orders your food every week, always through an aggregator | A gift in the bag for the first order in your own bot |
| 6 | Lapsed guests, personal depth | He stopped, and nothing in the data says why | The smallest offer that works for his type |

### Ideas not written up

| Idea | In one line | Why it waits |
|---|---|---|
| Smog and snow day | Some guests order only in bad weather. On a Beijing platform, 100 µg/m³ more PM2.5 gave 7.2% more orders ([Chu, Liu and Salvo 2021](https://news.nus.edu.sg/air-pollution-drives-food-delivery-consumption-and-plastic-waste/)) | Demand rises by itself on those days, so the right move is to hold discounts back. Needs a weather feed |
| Weak weekday | Double points on Mondays raised Monday visits 39% with no loss on other days ([Paytronix](https://www.paytronix.com/resources/case-studies/double-points), vendor case) | Close to the paused quiet-hours idea |
| The season's dish is back | Last winter she ordered a soup nine times. It returns in December | One receipt study found that limited-time items did not bring back lapsed guests ([SmartBrief](https://www.smartbrief.com/original/ltos-here-today-and-gone-tomorrowbut-do-they-leave-roi-behind))† |
| Office crew | Six people order lunch to one business centre, each paying a delivery fee. All six stop in one week: the office moved | Needs delivery points grouped, which is close to personal data |
| Rescue order | His order at a rival was cancelled; another restaurant offers the same dish within the hour | Needs live data, and takes a guest from another Delever client at its worst moment |
| A yearly date | A big order on the same date every year | Feels like being watched, and needs two years of history |
| Occasion split, taste twin | Variants of scenarios 3 and 2 | Described in the first version |

### Considered and left out

| Idea | Why it is not in the list |
|---|---|
| Price-sensitive switcher | Not a separate move: it is the "discount habit" input that sizes the offer in scenarios 1 and 6 |
| Quiet-hours offers | Paused by your decision |
| Party size from the order comment | Refill drops comments as personal data. Scenario 14 uses the size of the basket instead |

### What is safe to say on a slide

| Claim | Source | Strength |
|---|---|---|
| Measured against a control group, messaging adds single digits: 7.9% of all orders at a 16-city sushi delivery chain. One mailing tool claimed +77% where the control group showed +4.8% | [Mnogo Lososya](https://mindbox.ru/journal/cases/mnogolososya/), [PlayAnalytic](https://workspace.ru/cases/kontrolnaya-gruppa-v-crm-rassylkah-kak-servis-rassylok-zavysil-effekt-v-16-raz-i-kak-eto-proverit/) | Control group, published by the vendor |
| A 10% win-back code converted only 1.2 times the no-message control. Choosing who gets the code cut the cost per returned customer by 25% | [Kuper](https://mindbox.ru/journal/cases/kuper/) | Control group, published by the vendor |
| An offer that is too small is invisible: 50 points returned no more guests than no offer, 100 points 2.2 times as many, 150 points 4.4 times | [Rostic's](https://mindbox.ru/journal/cases/rostics/) | Control group, published by the vendor |
| A deep coupon aimed at a rival's customers lifted purchases by about 3 points, and by about 1 point once the rival answered. Price wars cancel out, so Refill pays only the gap | [Dubé et al. 2017](https://doi.org/10.1287/mksc.2017.1042) | Field experiment, cinemas |
| Guests rotate: about 20 chains a year, with or without a loyalty card | [Circana, via PMQ](https://www.pmq.com/restaurant-traffic-from-loyalty-programs-doubled-over-the-past-five-years-study-shows/) | Receipt data, US |
| When an ordered item is out of stock, the sale happens 62% of the time instead of 86%, the rest of the basket suffers, and later orders fall. A discount was the least profitable reply | [Anderson, Fitzsimons and Simester 2006](https://www.kellogg.northwestern.edu/faculty/anderson_e/htm/personalpage_files/Papers/Measuring_and_Mitigating_the_Costs_of_Stockouts.pdf) | Field experiment, US mail order |
| People who move close 60% of the gap to their new area's brand choices at once | [Bronnenberg, Dubé and Gentzkow 2012](https://www.nber.org/papers/w16267) | Household purchase data, US groceries |
| After a late ride customers spend 5 to 10% less. A small credit sent at once wins it back; an apology alone does not | [Halperin et al.](https://doi.org/10.1093/ej/ueab062), [Cohen et al.](https://doi.org/10.1287/mnsc.2021.3991) | Field experiments, ride-hailing |
| A restaurant group moved own channels from 25% to 55% of delivery revenue with a QR code in the bag | [Uryuk](https://mindbox.ru/journal/cases/uryuk/) | Before and after, no control |
| Tashkent has 189,147 university students, and this winter's break is 28 days, from 21 December | [talimxabarlari.uz](https://talimxabarlari.uz/ru-uz/80851/), [spot.uz](https://www.spot.uz/ru/2026/12/17/winter-holidays/) | Official figures, local press |

Do not use: "acquiring a guest costs 5 times more than keeping one", "5% more retention gives 25 to 95% more profit", "98% of SMS are opened", "70% of new guests never return", "a habit locks in after three orders", "rain adds 20 to 50% to orders" (none traces to a primary study), Whopper Detour's "37 to 1" return (method undisclosed), and the Starbucks Deep Brew figures (no primary source).

## B. Can anyone see that a guest went to a rival?

**Update, 19 December, night.** You confirmed that Delever supports cross-restaurant analysis. This section stays as the record of what an outsider can verify from public sources. Which restaurants and which orders the cross-restaurant view covers is for Delever to say (section F).

**Short answer from public sources.**

- From MaxWay's own data: no. Refill sees a guest go quiet. It never sees where he went.
- Delever could see it only when three things hold together: the rival is also on Delever, the guest ordered through the rival's own channel with a phone number, and both restaurants and the guest agreed to it.
- By public evidence, Evos is not on Delever. So "MaxWay to Evos" cannot be observed by Delever or Refill at all.
- The parties that do see rival orders are the aggregators (mainly Yandex Eats) and the payment apps. They keep the identity and sell targeting, never the data.

### B1. Who is on Delever (public evidence, checked 2026-12-19)

| Chain | On Delever? | Evidence | Confidence |
|---|---|---|---|
| MaxWay | Yes | The iOS app is published by "DELEVER, MCHJ" ([App Store](https://apps.apple.com/us/app/maxway/id1565502018)). Delever's founder ran MaxWay's call centre until 2023 ([The-Tech.media, Oct 2024](https://the-tech.media/articles/delever-uz-startap-kotoryj-zanimaetsya-dostavkoj-edy-v-uzbekistane-i-kazahstane)) | High |
| Oqtepa Lavash | Claimed by Delever; current status unknown | Delever's case page cites an Oqtepa Lavash case ([delever.uz/case-studies](https://delever.uz/case-studies)). Its current app comes from another vendor, Foodpicasso ([App Store](https://apps.apple.com/us/app/oqtepa-lavash/id6744400909)) | Medium |
| Evos | No evidence. Own app and loyalty | App published by its own company ([App Store](https://apps.apple.com/us/app/evos-uz/id1595897228)); own rewards program since October 2026 ([Afisha.uz](https://www.afisha.uz/ru/restaurants/2026/10/21/evos)) | Medium-high that it is not on Delever |
| Feed Up, Street 77 | No. Another vendor (Exord Soft) | [App Store developer page](https://apps.apple.com/us/developer/-/id1523994134) | High for Feed Up, medium for Street 77 |
| KFC Uzbekistan | No. LoyaltyPlant | [LoyaltyPlant KFC page](https://kfc.loyaltyplant.com/) | Medium |
| Les Ailes, Chopar Pizza | No evidence. In-house | [App Store](https://apps.apple.com/us/app/les-ailes-uzb/id1616011426) | Medium |
| Bellissimo Pizza | No evidence. Own app | [App Store](https://apps.apple.com/uz/app/bellissimo-pizza/id1507547994) | Medium |
| Yaponamama | Yes (app) | App published by "DELEVER, MCHJ" ([App Store](https://apps.apple.com/uz/app/yaponamama-oila/id1457179873)) | High for the app |
| Smaller brands | Yes | Mazza Somsa, Sagna Pizza, Bek Osiyo, Kebab House, Perfetto Food and others sit under Delever's developer account ([App Store](https://apps.apple.com/us/developer/delever/id1788864958)) | High |

What this means: of the large fast-food chains, only MaxWay is confirmed and Oqtepa Lavash is claimed. Delever's 1,400+ venues ([delever.uz](https://delever.uz)) are mostly small and mid-size brands. A Delever network is therefore strongest for those brands and weakest for the "MaxWay against Evos" story.

### B2. What the aggregators pass to a restaurant

| Aggregator | Phone | Stable guest id | Source |
|---|---|---|---|
| Yandex Eats | A phone that "may include extension" (a relay number). The real phone only if the guest consented | None. Only an order id | [Yandex Eats Vendor API](https://yandex.com/dev/eda-vendor/doc/en/ref/Orders/partner.order.create.md) |
| Wolt (left Uzbekistan in March 2026) | Not shared, except in a few markets | None | [Wolt Order API](https://developer.wolt.com/docs/api/order) |
| Uzum Tezkor | No public documentation found | Unknown | none |

Aggregator ad tools let a restaurant target "new" or "lapsed" guests of its own store ([Wolt Ads](https://merchant.wolt.com/en/alb/wolt-ads/restaurants-and-stores), [Yandex Eats promos](https://yandex.com/support/eda-vendor-ru/ru/tools/stocks)). None publicly offers "guests of rival X", and none lets a restaurant message a named person.

One thing does not fit yet. The real tenant shows aggregator guests with a stable client id, while the public Yandex documentation says no guest id is passed. Delever probably builds the id from the phone it receives. Whether that phone is real or a relay number decides whether aggregator guests can ever be matched across restaurants. This is open question 2 below.

### B3. The options, ranked by honesty and feasibility

| Rank | How Refill would know | What it really tells | Feasible | Verdict |
|---|---|---|---|---|
| 1 | **Own data plus public prices.** The guest went quiet, and his usual dish costs more than at rivals | "Probably left over price." Claims nothing about where he went | Today, one restaurant | **Use as the base of scenario 1** |
| 2 | **Ask him.** One tap in the bot: "Why did you stop? Price, late delivery, I order elsewhere, other" | His own answer. The most honest signal there is | Today, for guests reachable in the bot. Few will answer | **Add: it is cheap and it checks option 1** |
| 3 | **Delever network with consent.** A hashed phone still orders at another member restaurant | "Still orders in this category elsewhere", with no restaurant named | Months. Needs rivals on Delever (Evos is not), own-channel orders, guest and restaurant consent | **Show in the demo as simulated; pitch as the roadmap** |
| 4 | **A payment app as partner** (Click, Payme, Uzum). It sees a payment to the rival | A true switch, across every restaurant | Needs a partner and a legal basis for using payment data. The model exists: card-linked offers, where the bank keeps the identity and the merchant pays per returned guest ([Cardlytics 10-K](https://www.sec.gov/Archives/edgar/data/1666071/000166607123000032/cdlx-20221231.htm)) | **One line in the pitch: the mentors are from Click** |
| 5 | **Aggregator ad tools** | The aggregator knows; the restaurant buys reach and gets no data | Today, outside Refill | Mention only |
| 6 | Matching phones across restaurants without consent, or buying data | A true switch | Never | **Do not do it** (section D) |

**What to say on stage:** "We do not see your guest at the rival. We see him go quiet, and we know what the rival charges for his usual dish. Inside a Delever network, with his consent, we would also see that he still orders, without learning where."

Precedents for a network like option 3, one line each: Square shows sellers in one shared consumer app, and a seller can message only its own followers ([Square](https://squareup.com/us/en/press/neighborhoods-adds-more-sellers)). Olo lets one guest account work across brands that opted in ([PYMNTS](https://pymnts.com/?p=1427566)). Thanx and Punchh refuse any shared network and sell that as a feature ([Thanx](https://thanx.com/thanx-vs-punchh)).
## C. Public menu prices

Seen on 2026-12-19, about 22:00 Tashkent time. Delivery menus on each chain's own site, central Tashkent, in UZS. "[YE]" marks a price seen only on Yandex Eats. Weights are in brackets where the menu gives them.

| Item | MaxWay | Evos | Oqtepa Lavash | FeedUp | Les Ailes |
|---|---|---|---|---|---|
| Beef lavash, large | 40,000 (360 g) | 42,000 (355 g) | 37,000 (366 g) | 45,000 (300 g) | none |
| Beef lavash, medium | 35,000 (250 g) | 36,000 (253 g) | 32,000 (250 g) | 29,000 (145 g, smaller) | none |
| Chicken lavash, large | 36,000 | 38,000 | 35,000 | 39,000 | 33,000 (chicken wrap) |
| Cheese lavash, large, beef | 43,000 | 47,000 | 40,000 | none | none |
| Beef shawarma | 38,000 (320 g) | 39,000 (350 g) | 35,000 (315 g) | 40,000 | none |
| Hamburger | 36,000 | 38,000 [YE] | 34,000 | 41,000 | 31,000 (chicken) |
| Cheeseburger | 38,000 | 41,000 [YE] | 36,000 | 44,000 | 32,000 (chicken) |
| Lavash combo (lavash, fries, drink) | 58,000 | 64,000; a coupon combo at 51,000 | 59,000 | 64,000 | 71,000 |
| Burger combo (burger, fries, drink) | 54,000 | 65,000 | 55,000 | 65,000 | 48,000 |
| Fries, standard | 20,000 | 20,000 | 19,000 | 19,000 | 20,000 |
| Cola or Pepsi, 0.4 l | 10,000 | 10,000 | 9,000 | 11,000 | 12,000 (0.5 l) |
| Hot-dog | 18,000 | 21,000 [YE] | 19,000 | 24,000 | 25,000 |

Combos are not identical: Evos and Oqtepa Lavash add two nuggets, and drink sizes differ.

### Gap against MaxWay (own sites)

| Item | Evos | Oqtepa Lavash | FeedUp |
|---|---|---|---|
| Beef lavash, large | +2,000 (+5.0%) | −3,000 (−7.5%) | +5,000 (+12.5%) |
| Chicken lavash, large | +2,000 (+5.6%) | −1,000 (−2.8%) | +3,000 (+8.3%) |
| Beef shawarma | +1,000 (+2.6%) | −3,000 (−7.9%) | +2,000 (+5.3%) |
| Hamburger | +2,000 (+5.6%) [YE] | −2,000 (−5.6%) | +5,000 (+13.9%) |
| Lavash combo | +6,000 (+10.3%); the coupon combo is −7,000 (−12.1%) | +1,000 (+1.7%) | +6,000 (+10.3%) |

### The same dish on Yandex Eats against the chain's own site

| Chain | Finding |
|---|---|
| MaxWay | 99 of 104 matched items cost the same. Four cost 1,000 more |
| Evos | 112 of 120 matched items cost the same |
| Oqtepa Lavash | Dearer on Yandex Eats by 5.6% at the median (113 items). Large lavash: 37,000 on its site, 42,000 on Yandex Eats (+13.5%) |
| Les Ailes | All 109 matched items are dearer, by 18.8% at the median |
| FeedUp | The same on the 8 items checked |

Yandex Eats adds its own charges for every chain: delivery of 3,000 to 6,000 UZS under a 50,000 order (free above), a service fee from 4,990, and a small-order fee of 8,000 under 25,000.

### What the prices say

- **MaxWay is not the expensive one.** It is cheaper than Evos and FeedUp on every single item compared. Only Oqtepa Lavash is cheaper, by 1,000 to 3,000 UZS (3 to 8%).
- **So the price-gap offer is cheap.** Matching Oqtepa Lavash on a large lavash costs 3,000 to 4,000 UZS. A blanket 20% on the same lavash costs 8,000.
- **The gap depends on the channel.** On Yandex Eats, Oqtepa's large lavash costs 42,000, which is more than MaxWay's 40,000. A guest on the aggregator sees the opposite ranking. The gap must be computed for the channel the guest uses.
- **Rivals compete with coupons and combos, not list prices.** Evos's coupon combo at 51,000 undercuts MaxWay's 58,000 combo by 7,000. `price_watch` has to read promo pages too.
- **MaxWay charges almost the same on Yandex Eats as on its own site.** "Cheaper in our bot" is therefore not an argument MaxWay has for scenario 5; the gift is.

### Sources and limits

| Chain | Source | Channel |
|---|---|---|
| MaxWay | [maxway.uz](https://maxway.uz/) | Own site |
| Evos | [evos.uz/ru](https://evos.uz/ru) (six Tashkent branches, same prices) | Own site |
| Oqtepa Lavash | [oqtepalavash.uz](https://oqtepalavash.uz/) | Own site |
| FeedUp | [feedup.uz/uz](https://feedup.uz/uz) | Own site |
| Les Ailes | [lesailes.uz/tashkent](https://lesailes.uz/tashkent) | Own site |
| All five | Yandex Eats listings, `eda.yandex.ru/restaurant/<slug>`: `max_way_pkcvx`, `evos__h7zgm`, `_oqtepa_lavash`, `feed_up_f9j7p`, `les_ailes__4mx6z` | Aggregator |

Not verified:

- Uzum Tezkor prices: the site shows nothing without a saved address.
- Wolt: closed in Uzbekistan on 5 March 2026 ([Kun.uz](https://kun.uz/en/news/2026/02/25/wolt-announces-exit-from-uzbekistan-market)).
- Own-channel delivery fees and minimum orders: not shown without an address.
- Evos's hamburger, cheeseburger and hot-dog exist only on Yandex Eats, so their own-site price is unknown.
- KFC was readable only on Yandex Eats and is left out.
- Plov prices were not collected. The plov prices in section E are invented.

The prices were read once, at one central location, by a research pass. Re-check a number on the chain's site before it goes on a slide.
## D. Law and business risk

This is background research, not legal advice. The primary texts were read on lex.uz on 2026-12-19. "Reading" marks my interpretation where no official clarification exists.

**Update, 19 December, night.** You said Delever has an established way to run cross-restaurant analysis. D1 and D4 are the checklist that way has to meet. In D2, "No" means "not without that basis".

### D1. What the law says

| Rule | What it means for Refill | Source |
|---|---|---|
| **PP-265 is real and in force since 1 November 2026.** Advertising SMS needs the person's written or electronic consent. Advertising calls and notifications over mobile networks are banned from 18:00 to 09:00. Firms that send bulk SMS or calls must be registered. Operators must block on the subscriber's request | `outreach.py` already sends only 09:00-18:00. Telegram and push are not named in the text, so whether they are covered is unresolved: keep the same hours on every channel | [PP-265, point 11](https://lex.uz/docs/8329412), 15 July 2026. Operator rules follow from 17 March 2027 ([Spot.uz](https://www.spot.uz/ru/2026/12/17/telecom-rules/)) |
| **Data may be used only for the purpose stated when it was collected.** A new purpose needs new consent | A phone number given to restaurant A for an order cannot be used for restaurant B's marketing | [ZRU-547](https://lex.uz/ru/docs/4396428), Arts. 12 and 19 |
| **Databases with incompatible purposes must not be merged** | A network-wide guest base built from each restaurant's order data is exactly this, unless the guest agreed | [Model Procedure, para 5](https://lex.uz/ru/docs/6663967) |
| **Passing data to a third party needs consent**, and the guest must be told within three days | Even passing only the benefit ("he is still active elsewhere") is risky without consent. Reading | ZRU-547, Arts. 23 and 28 |
| **A hashed phone is still personal data.** Data stops being personal only when it can no longer be tied to a person | The hash exists to find the same person again, so it does not exempt anything. Reading | ZRU-547, Art. 16 |
| **Consent must be provable and can be withdrawn at any time.** Data is destroyed by the next working day | Store the consent text, time and channel. One stop list for the whole network | ZRU-547, Arts. 21 and 31 |
| **Fines.** Unlawful processing: 50 base units for an official. Unlawful processing with AI technologies (new in January 2026): 50 to 100 base units plus confiscation. A repeat is a crime | 50 base units is 22 million UZS. The AI clause applies directly to an agent | [Administrative Code, Art. 46-2](https://lex.uz/ru/docs/97661); [Criminal Code, Art. 141-2](https://lex.uz/ru/docs/111457) |
| **Advertising law.** Prior consent, Uzbek language first, marked as advertising. A comparison with a rival is allowed only if it can be proved and does not denigrate. Fine for improper advertising: 70 base units | The message never says "cheaper than X". It states the guest's own price | [ZRU-776](https://lex.uz/ru/docs/6052633), Arts. 5, 6, 16, 18, 30, 47 |
| **Competition law.** A lower price aimed at a rival's guests is not banned as such (reading). Banned: incorrect comparison, using a rival's commercial secret, agreements between rivals on prices or discounts, and an outside party coordinating them. Fines: 2% to 5% of revenue | Delever must not set or align discounts between member restaurants, and must not show one member another's prices or volumes | [ZRU-850](https://lex.uz/ru/docs/6518383), Arts. 19, 21, 42 |
| **Commercial secrets.** A guest list is a secret if the restaurant treats it as one. A platform holding it under contract must keep it confidential | Delever needs each restaurant's written agreement before its data feeds any network signal | [ZRU-374](https://lex.uz/ru/docs/2460799), Arts. 8, 10, 13, 14 |

### D2. What this means for each scenario

| Scenario | Lawful on today's data? | What it needs |
|---|---|---|
| 1 Price-gap win-back (own data plus public menus) | Yes | The restaurant's own advertising consent, 09:00-18:00, no rival named, no "cheaper than" |
| 1 with the "seen elsewhere" signal | No | Guest consent to Delever for network signals, and both restaurants' agreement |
| 2 Taste match across restaurants | No | The same, plus Delever as the named sender. It starts with zero consented guests |
| 2 inside one restaurant | Yes | The restaurant's own consent |
| 3 Quiet here, active elsewhere | No | The same as the network signal in scenario 1 |
| 4 Bad order | Yes | Treat the apology with a gift as advertising: consent and hours apply |
| 5 Aggregator to own channel | Yes | A printed insert carries no personal data. Check the aggregator contract |
| 6 Lapsed guests | Yes | The restaurant's own consent |
| 7 to 11 (dish switch, speed switch, share slip, promo raid, trade-down) | No | The same as the network signal in scenario 1. The message comes from the restaurant he already orders from, which makes these easier than scenario 2 |

### D3. Business risk for Delever

| Risk | Why it is real |
|---|---|
| A paying client's data moves its guests to another client | This is what restaurants dislike about aggregators, and Delever sells itself as the way out of them |
| The largest chains have the most to lose and will not join | Evos is not even on Delever. A network of small brands helps small brands |
| It looks like favouring MaxWay | Delever grew out of MaxWay, and MaxWay is the demo tenant |
| A discount race | If every member undercuts every other, all of Delever's clients lose margin |
| Delever as the hub that aligns rivals' discounts | Competition law, Art. 19 |
| Guests feel watched | One "we saw you order elsewhere" message is enough |

### D4. A design that stays legal and keeps restaurants on side

| # | Rule | Detail |
|---|---|---|
| 1 | Opt-in, give to get | A restaurant joins by contract. Its data feeds the network only if it also receives the network's signals. Outside the network it is neither source nor beneficiary |
| 2 | The guest agrees with Delever | A separate, unticked box in the bot or app: "personal offers from partner restaurants, based on my orders in the network". Advertising consent is a second box |
| 3 | Delever computes, restaurants never look | A restaurant sees counts and the results for its own guests. It never sees another restaurant's guests, where a guest orders, or what he spends there |
| 4 | Yes or no, never where | The only signal is "still orders in this category elsewhere". It is raised only when at least three other member restaurants serve that category in the area, so it cannot point at one rival |
| 5 | Public prices only | The price gap comes from public menus. The price a guest actually paid at another restaurant is never used |
| 6 | Each restaurant sets its own discount and budget | Delever does not suggest a common discount level and does not divide guests between members |
| 7 | The sender is the brand the guest knows | Win-back: the restaurant's own bot. Taste match: Delever, under its own consent |
| 8 | One network cap | At most one network-triggered message per guest in 30 days across all restaurants. 09:00-18:00 on every channel. STOP in every message, one stop list for the network |
| 9 | Careful wording | No rival named, no hint of what the network knows, no "cheaper than", Uzbek first, marked as advertising, promo terms stated |
| 10 | Donors are protected (scenario 2) | Only guests who already split a dish between places are eligible. A restaurant's loyal guests are never offered to others. The donor sees the measured effect on its own orders |
| 11 | Nothing personal leaves Uzbekistan | No phones or names in prompts to a language model. Hashing happens inside Delever. Refill already stores only hashed ids |
## E. Synthetic data spec (spec only: nothing is generated yet)

> **On hold (20 December).** This spec covers scenarios 1 to 11 as they stood in the previous version. You asked to read the scenarios first. It will be rewritten for the scenarios you choose, and no data is generated before that.

You read this and choose the scenarios. No data and no code exist for it yet. Each scenario's group can be switched on or off; the rest of the world stays the same.

### E1. Rules

| Rule | Detail |
|---|---|
| Everything is marked simulated | Restaurant names end in "(simulated)". Branch names start with `SIM-`. Guests are "Guest N". Phones use the unassigned `+998 00` prefix, as in `fixture.py`. `dlv_meta` gets `fixture: true` and `simulated: true`. The dashboard shows a banner: "Simulated network: invented restaurants, guests and numbers." |
| No real company in the data | The home restaurant stays "Demo Burger (simulated)", not MaxWay. Other restaurants are "Chain B" to "Chain E". Dish names are generic ("Lavash classic", "Plov"). Real names appear only in sections B, C and D of this file. |
| No real MaxWay numbers | Every rate below is a number we set. None is measured from the real tenant. |
| Exact Delever shapes | Same tools and fields as `fixture.py` and `delever_schema.json`. Money is integer UZS, discounts are negative, a business day runs 05:00 to 05:00, and paging limits match (50 and 100). |
| One fake Delever per restaurant | A real Delever login sees one restaurant. So the network is a set of separate fake tenants, each answering only for itself. |
| Runs on the 8 GB laptop | Generate and sync one restaurant at a time. |

### E2. Restaurants

| Key | Name in the data | Role in the story | Branches | Prices against home | Aggregator share of orders (set by us) |
|---|---|---|---|---|---|
| home | Demo Burger (simulated) | The restaurant Refill works for. MaxWay-shaped: fast food, many branches, mostly aggregator orders | 6 | base | 70% |
| B | Chain B (simulated) | Fast-food rival with cheaper lavash and faster delivery in two areas. Scenarios 1 and 7 to 11 | 5 | lavash 8% cheaper, burger 6% cheaper, combos the same at list price, one coupon combo 12% cheaper | 65% |
| C | Chain C (simulated) | Plov and national food, large. Scenarios 2 and 3 | 4 | different menu | 50% |
| D | Chain D (simulated) | Plov and national food, mid-size. Scenarios 2 and 3 | 3 | different menu | 50% |
| E | Chain E (simulated) | Small plov restaurant that wants new guests. Scenario 2 only | 2 | plov priced between C and D | 40% |

The fast-food price gaps follow the real public gaps in section C, rounded, without the real names. If scenario 2 is not chosen, Chain E is dropped.

### E3. Shapes to add to the fixture

The fixture already answers `get_restaurant`, `get_branches`, `get_sources`, `get_payment_types`, `get_branch_orders_with_products`, `search_orders` and `get_menu_products`. The scenarios need five additions. Every field name below is already in `delever_schema.json`.

| Addition | Fields | Needed for |
|---|---|---|
| A `restaurant` column on synced orders | Filled once per tenant during sync, from `get_restaurant` | Scenarios 1, 2, 3 and 7 to 11. `routines.py` switches to network mode when this column holds more than one restaurant |
| A network guest key | `net_ref = "net_" + HMAC(network salt, phone)`, computed in memory before the phone is dropped | Scenarios 1, 2, 3 and 7 to 11. Today `guest_ref` is a hash of `client_id`, and `client_id` differs per restaurant, so it cannot join two restaurants |
| A network opt-in flag per person | Not a Delever field today. In the fixture: a made-up flag "agreed to offers from partner restaurants" | Scenario 2. Without it a guest gets no message from a restaurant he never ordered from |
| `get_order_report` | `id`, `delivery_type`, `source`, `payment_type`, `order_amount`, `discounts`, `discount_price`, `created_at` (DD.MM.YYYY HH:MM:SS), `vendor_accepted_time_amount`, `vendor_ready_time_amount`, `courier_delivered_time_amount`, `total_time`, `status` | Scenarios 4 and 8, for every restaurant. `sync.py` does not read this tool today |
| `get_menu_products` with full price fields | `price`, `hall_price`, `base_price`, `aggregators: {source_id: price}`, `type` | Scenario 5 (own price against aggregator price, where a gap exists) and `delever_price_gap` |

Two honest limits go into the data on purpose:

- **The network key exists only when a phone exists.** An order placed through an aggregator gets no `net_ref` unless the same person also ordered through that restaurant's own channel. The spec assumes aggregators pass no usable phone (section B). If they do, one setting relaxes this.
- **The network salt belongs to Delever.** In the story, Delever computes `net_ref`. A restaurant's own view never contains another restaurant's guests.

### E4. People and identity

| Item | Value (set by us) |
|---|---|
| People | 14,000 (about 6,700 of them in planted groups and decoys, if all eleven scenarios are chosen) |
| Restaurants a person orders from | one: 45%, two: 35%, three or more: 20% |
| Client id | A different `client_id` in each restaurant, as in a multi-tenant system (assumption; see the open questions) |
| Phone | One fake phone per person, the same in every restaurant. This is what makes the hashed key match |
| Linkable people | People with at least one own-channel order in a restaurant: about 45% at home |
| Agreed to network offers | 25% of linkable people (invented; the real number today is zero) |
| Shared aggregator account | 8% of Uzum Tezkor orders sit under one shared client ("UZUM Tezkor"), as in the fixture. They are excluded from guest analysis |
| Price sensitivity | low 40%, medium 40%, high 20%. Hidden: Refill must infer it from discount use |

### E5. Volume and distributions

| Item | Value (set by us) | Source of the shape |
|---|---|---|
| Period | 90 days, ending today | 60 days give a rhythm; 30 more give room for a habit to break |
| Orders | about 125,000 in total: home 52,000, B 33,000, C 18,000, D 14,000, E 8,000 | Sized for the laptop |
| Order lines | about 340,000 | 1 to 3 dishes plus packaging |
| Rhythm | Per person and restaurant, a gap between orders with a median of 9 days (range 3 to 30). 20% of people order once and never return | Fixture: 5 to 18 days, 20% one-time |
| Check | Average 70,000 to 85,000 UZS. Group orders (4 or more dishes, 150,000 to 300,000 UZS) are 6% of weekend evening orders | Dish prices from section C |
| Hours | The fixture's hourly curve: peaks at 12-13 and 19-20, a tail to 03:00, closed 04-09. Plov restaurants peak at lunch only | `fixture.py` HOURLY |
| Channels at home | Aggregator 70% (Yandex Eats 55%, Uzum Tezkor 45% of those). Own 30% (bot 60%, app 30%, website 10%). No Wolt: it left Uzbekistan in March 2026 | Fixture mix, Wolt removed |
| Blanket promos | A "1+1" line discount on 5% of orders. An aggregator promo of about 20% on 30% of aggregator orders. An abandoned-cart discount on 3% of own-channel orders | Fixture, plus the promos named in the brief |
| Cancelled orders | 4% | Fixture |
| Late orders | 8% take over 60 minutes door to door; the usual time is 30 to 45 minutes | Set by us |
| Aggregator price markup | Home: none. Chain B: 6% dearer on aggregators than in its own bot | Section C: MaxWay's public prices are almost the same on both; Oqtepa Lavash's are 5.6% dearer on Yandex Eats |

Size on the laptop: under 400 MB of memory when one restaurant is generated at a time, a DuckDB file under 60 MB, and under one minute to generate and sync.

### E6. Planted signals per scenario

Each group comes with decoys, so a rule that fires on everyone fails visibly.

| Scenario | Planted group | Timeline | Prices and channels | Decoys |
|---|---|---|---|---|
| **1. Price-gap win-back** | 480 home regulars whose usual dish is Lavash classic (in 60% or more of their orders) | Days 0-55: an order at home every 5 to 9 days. Day 40: home raises the lavash price by 8%. Days 50-60: the last home order. After that: an order at Chain B every 5 to 9 days | Home lavash 39,000, was 36,000. Chain B lavash 36,000 in its own bot and 38,000 on aggregators. Gap 3,000 UZS (8%); the offer brings it to 35,000. 60% of the group are reachable (bot or app); 40% are aggregator-only. 320 of the 480 are linkable to Chain B by phone; for 160, the Chain B orders come through an aggregator and stay invisible | 480 regulars with the same price exposure who keep ordering at home. 300 who stop everywhere (moved away). 150 slow regulars who order every 25 to 30 days and only look quiet |
| **2. Taste match** | 300 people who order plov at both Chain C and Chain D, at least 3 times each, and never at Chain E. 200 of them agreed to network offers | Steady for 90 days: plov every 6 to 10 days, split about 55/45 between C and D | Plov 38,000 at C, 34,000 at D, 36,000 at E. All 300 live in areas where Chain E has a branch | 250 people loyal to one plov restaurant (10 or more orders at C, none at D): they must get no message. 150 plov buyers outside Chain E's area. 100 who match but did not agree to network offers |
| **3. Quiet here, active elsewhere** | 180 people who rotate between three restaurants | Home about every 7 days, Chain C every 10, Chain D every 14. On day 60 one of the three habits stops and the other two continue | For 100 people the quiet one is home. For 80 it is Chain D, which shows the network working for every member, not only for home. All 180 are linkable | 150 rotating people with no break. 120 people who stop at all three |
| **4. Bad order, then silence** | 150 home regulars with a rhythm of 6 to 10 days | Between days 62 and 80, their last order is bad: 100 arrive in 85 to 120 minutes, 50 are cancelled by the restaurant. 70% of them never order again | Usual check 60,000 to 90,000. Half are reachable | 150 regulars with one equally late order who keep ordering. Normal churn without a bad order continues at the base rate |
| **5. Aggregator to own channel** | 200 aggregator regulars who used the bot or app at least once (reachable), and 300 who never did | Steady orders every 6 to 10 days, all through an aggregator in the last 30 days. Includes the 45 "moved from bot to aggregator" guests the fixture already plants | Usual dish 39,000 on both channels (no markup at home). Gift on the first own-channel order: 6,000 UZS. Commission 20% (the current setting in `offers.py`) | 200 own-channel regulars who never left |
| **6. Lapsed guests, personal depth** | 300 lapsed guests in three hidden types, 100 each | The last order is 3 to 6 times the guest's own rhythm ago | Type "full-price regular": never used a discount. Type "discount hunter": ordered only on promo days. Type "long gone": 60 or more days silent, one or two orders in total | The 150 slow regulars from scenario 1 serve as the decoy for a fixed "14 days silent" rule |
| **7. Dish switch** | 300 home regulars who order a burger weekly and add a lavash to 60% or more of those orders | Until day 55 both dishes at home. After that the burger orders continue at home with no lavash, and a lavash order appears at Chain B every 7 to 10 days | Home lavash 39,000, Chain B lavash 36,000. 60% reachable | 200 who dropped the lavash everywhere (no offer: price played no part). 200 who keep both dishes at home |
| **8. Speed switch** | 200 home regulars in the areas of two home branches | From day 45 those two branches deliver in 60 to 70 minutes, up from 40. By day 60 these guests order from Chain B, which reaches them in 30 to 35 minutes | Their usual dish is a burger at the same price in both restaurants, so price explains nothing | 200 regulars in the same two areas who stay. 150 who moved to Chain B from fast home branches (a price switch, which must get the scenario 1 offer) |
| **9. Share slip** | 300 people who order about five times a month in the category | Weeks 1-6: four of five orders at home, one at Chain B. Weeks 7-13: two of five at home, three at Chain B. The total stays level and they never go silent at home | Same dishes and checks throughout | 200 whose orders fell everywhere (they eat out less). 200 steady splitters who were always half and half |
| **10. Promo raid** | 400 home regulars who place one discounted order at Chain B during its "1+1" week (days 70 to 76) | 300 "tourists" return to their home rhythm and never order at Chain B again. 100 "defectors" order at Chain B again at full price within 14 days and stop at home | The promo order carries a line discount named "1+1". The second order carries none | The tourists are the decoys: a rule that messages all 400 wastes three offers in four |
| **11. Trade-down** | 200 home regulars with combo checks of 55,000 to 65,000 | From day 45 their checks are 30,000 to 38,000 everywhere: 70% of their orders at Chain B on single items, 30% at home on a medium lavash | Home has items in the new range: medium lavash 34,000, mini box 32,000 | 150 with a steady high check who moved to Chain B (a price switch, not a trade-down: a value item is the wrong offer for them) |

### E7. What Refill should report on this data (the test of the spec)

| Scenario | Expected finding |
|---|---|
| 1 | About 288 reachable price-gap guests (60% of 480), enough for three groups of 96. Of the 480, about 320 show "seen elsewhere" in network mode and 160 show as plain lapsed, which states the coverage limit openly. The 480 loyal price-exposed decoys get no offer. The 300 who moved away rank low |
| 2 | 200 guests eligible for Chain E's offer. 100 match the taste but are blocked for lack of consent, and the report shows that count. The 250 one-restaurant loyalists are never proposed |
| 3 | 100 "restaurant" habits in `gap` status for home and 80 for Chain D. The 120 who stopped everywhere are `lapsed`, not `gap` |
| 4 | 150 guests flagged "bad last order, silent since". The 150 decoys are flagged "late once, still ordering" and get no offer |
| 5 | 200 reachable guests with the commission lost per month, and 300 marked "not reachable: bag insert only" |
| 6 | Three different offers: a reminder with no discount, the smallest discount or none, and no contact |
| 7 | 300 guests with "dish moved" and an add-on offer on the lavash. The 200 who dropped the dish everywhere get none |
| 8 | 200 guests with the reason "faster elsewhere" and no price offer. Two home branches flagged for slow delivery. The 150 price switchers are routed to scenario 1 |
| 9 | 300 guests flagged as slipping while still active. The 200 who eat out less and the 200 steady splitters are not flagged |
| 10 | 400 guests marked "tourist" in the promo week with nothing sent. Two weeks later 100 of them are marked "defecting" and get an offer |
| 11 | 200 guests offered an item in their new price range with no discount. The 150 high-check switchers get the price offer |

### E8. Optional: a hidden response, to demo "measured against control"

`outreach.py` measures a plan after the next sync. To show that on stage, the fixture needs a second state, "7 days later", in which guests come back at planted rates. All rates are invented and shown as simulated. They are set near the public evidence in section A: lifts of a few points, at most about 2.5 times the control.

| Scenario | No offer (control) | Generic 15% off | The scenario's own offer |
|---|---|---|---|
| 1 Price gap | 6% return in 7 days | 11% | 15% (price matched to the public gap) |
| 2 Taste match | 1% try Chain E in 14 days | not used | 6% try it; a third of those order a second time. Orders at C and D fall slightly, and the report shows by how much |
| 3 Quiet here, active elsewhere | 8% | 12% | 15% (their usual dish, sent an hour before their usual time) |
| 4 Bad order | 5% | 8% | 12% (apology and free delivery, sent the next morning) |
| 5 Own channel | 3% move by themselves | 9% move | 12% move (a 6,000 UZS gift on the first own-channel order) |
| 6 Lapsed | full-price regular 9%, hunter 14%, long gone 1% | 12%, 22%, 2% | reminder 11%; hunter held to 10% off 17%; long gone not contacted |
| 7 Dish switch | 7% add the dish again within 30 days | 12% | 18% (the dish as an add-on at the matched price) |
| 8 Speed switch | 5% return in 14 days | 7% (a discount does little here) | 13% (free delivery with a timed pre-order) |
| 9 Share slip | home share stays at 40% | rises to 46% | rises to 52% (reward on the second order in 14 days) |
| 10 Promo raid | tourists: 85% return by themselves; defectors: 8% | tourists 87%, defectors 14% | defectors only, 16%; the tourists get nothing, which saves 300 offers |
| 11 Trade-down | 6% order at home in 14 days | 9% | 14% (an item in the new price range, no discount) |

At these rates and group sizes, scenario 1 can show that price-match beats no offer (15% against 6% with 96 guests per group). It cannot show that price-match beats the generic code (15% against 11%): that needs about four times more guests. The demo should say so; it is what a single restaurant would see.

### E9. Agent tools each scenario needs

Existing tools are in `qayt/qayt/tools/delever_tools.py`.

| Scenario | Exists today | New (spec) |
|---|---|---|
| 1 Price gap | `delever_routines`, `delever_guest_routines`, `delever_explain_guest`, `delever_plan_offers`, `delever_send_list`, `delever_measure` | `price_watch`: public menu prices per dish family and chain, with source and date. `delever_price_gap`: home price against the cheapest comparable dish, and own price changes over time. A new goal `price_gap` in `delever_plan_offers`. `network_signal`: per guest "still orders in this category elsewhere: yes, no or unknown", with no restaurant named |
| 2 Taste match | `delever_patterns` (dish pairs inside one restaurant) | `dish_family`: maps differently named dishes in different menus to one family. `network_taste_match`: eligible guests for one restaurant's dish, counted and filtered by consent, with donors never named. A new goal `new_guest` |
| 3 Quiet here, active elsewhere | `delever_routines` already has the `restaurant` kind and the `gap` and `lapsed` statuses | `network_signal` (shared with scenario 1). A new goal `network_gap` |
| 4 Bad order | none | `delever_service_incidents`: late and cancelled orders, and guests whose last order was bad. A new goal `recovery`. Needs `get_order_report` in the sync (already on the read-only allowlist in `guard.py`) |
| 5 Own channel | `delever_patterns` (aggregator against own), `delever_plan_offers(goal="direct")` | `delever_channel_gap`: own price against aggregator price per dish, from `get_menu_products.aggregators` |
| 6 Lapsed | `delever_segments`, `delever_plan_offers(goal="winback")`, `delever_measure` | nothing |
| 7 Dish switch | `delever_routines` (the `dish` habit with status `gap`), the add-on message in `outreach.py` | `switch_card`: for one guest, compares here and elsewhere on price, minutes, discount, check and share, and names the main reason. Shared by scenarios 1, 7, 8, 10 and 11. `dish_family` |
| 8 Speed switch | none | `switch_card`. `delever_delivery_times`: door-to-door minutes per branch and area. Needs `get_order_report` in the sync |
| 9 Share slip | none | `network_share`: this restaurant's share of a guest's category orders, now and before. A new goal `share` |
| 10 Promo raid | `delever_patterns` (promo spikes inside one restaurant) | `switch_card`. `network_promo_watch`: marks first discounted orders elsewhere as "tourist" and second full-price orders as "defecting" |
| 11 Trade-down | none | `switch_card`. `delever_value_items`: this restaurant's items in a given price range, from `get_menu_products` |

One place needs a language model: matching dishes across menus ("Лаваш говяжий" and "Mol go'shtli lavash" are the same family) for `price_watch` and `dish_family`. Everything else is counting.


## F. Open questions

**The main one, for you: which scenarios do you choose?** The data spec is rewritten for your choice, and only then is data generated.

| Option | Scenarios | Note |
|---|---|---|
| My top five (recommended) | 1, 2, 3, 12, 16 | Your three, plus one where his life changed (he moved) and one where the restaurant changed something (the stop list). Three different offers on stage: a price, an address, a dish that is back |
| Reserve | 14 and 21 | Both have a date this month: New Year tables, and the winter break from 21 December |
| The switch family only | 1, 3, 7, 9, 10 | The earlier recommendation: one story, the switch card (see the appendix) |

**For Delever (Fakhriddin).**

1. Which restaurants are inside the cross-restaurant view? Is any fast-food rival of MaxWay among them?
2. What joins a guest across restaurants: the phone, or one shared client id?
3. Are aggregator orders joined too? The public Yandex Eats documentation says no guest id is passed and the phone is usually a relay number.
4. Per guest, can the agent read the other restaurant's dish, price and delivery minutes, or only a flag ("orders elsewhere")? Scenarios 1, 7 and 19 need the first; scenario 3 works with the second.
5. Under which consent do guests receive an offer that was triggered by their orders at another restaurant? Who is the sender?
6. In `get_order_report`, can a cancellation by the restaurant be told apart from one by the guest? Are courier times present on aggregator orders?
7. Does Delever keep a history of the stop list (dish, branch, from, to), or only its current state? Scenario 16 needs the history.
8. Is the delivery distance (`delivery_distance_km`) filled on every order, including aggregator orders? Scenario 12 needs it.
9. How many months of orders can be read? Scenarios 14, 21, 22 and 23 compare with the same weeks a year ago.

## How this was made, and its limits

- Four research passes on 2026-12-19: Delever's clients and aggregator data, public menu prices, Uzbek law, and effect evidence. The repo files named in the brief were read; none was changed.
- Three more passes on the night of 19 to 20 December, for scenarios 12 to 23: life in Tashkent (calendar, prices, housing, sport), personal triggers that other companies run, and behavioural evidence.
- Facts marked with a dagger (†) come from search summaries: the page was not opened. The other new facts were read through a fetch tool that returns an extract, so check any number once more before it goes on a slide.
- Local numbers are missing for most behaviours. No aggregator has published how Ramadan, New Year, weather, paydays or football matches change orders in Uzbekistan. The stories for scenarios 13, 14, 15, 19, 22 and 23 rest on the calendar and on evidence from other countries.
- The evidence is against two popular ideas: US fast-food spending does not follow payday, and limited-time dishes did not bring back lapsed guests in the one receipt study found.
- The legal section is a reading of the primary texts on lex.uz, not legal advice. Points marked "reading" have no official clarification.
- Prices were read once, at one central Tashkent location.
- No public study tests the cross-restaurant scenarios as described here; the first real control group will say more than any of them.
- No real MaxWay business number and no customer data is in this file.

---

## Appendix: longer notes on scenarios 1 to 11

These notes were written for the first two versions. They hold what the short cards leave out: how each scenario is measured, its risks, and the Delever fields it needs. Nothing in them was changed in this version.

### One engine for the switch scenarios: the switch card

Scenarios 1, 7, 8, 10 and 11 are the same move with different reasons. For each guest whose orders moved, the agent fills one card that compares the two sides, picks the largest difference, and sends the one offer that answers it.

| Compared for one guest | Example here | Example there | Delever source | Leads to |
|---|---|---|---|---|
| Price of the same dish family | 40,000 | 37,000 | `products[].price`; public menu | Scenario 1 or 7 |
| Door-to-door minutes | 62 | 34 | `get_order_report.total_time` | Scenario 8 |
| Was his first order there discounted | | yes | `discount_price`, discount names | Scenario 10 |
| Average check | 58,000 before | 35,000 now | `order_amount` | Scenario 11 |
| Share of his orders | 80% before | 40% now | `created_at` per restaurant | Scenario 9 |

If nothing differs, the agent sends no offer and the bot asks him why. The owner sees the offer and the reason in plain words ("faster elsewhere"). He never sees the other restaurant's name or numbers (section D).

### Notes on 1. Price switch, or price-gap win-back (your "competitor switch")

| | |
|---|---|
| **Story** | A guest ordered the same lavash from MaxWay every Friday evening through the bot, nine times in two months. The lavash price went up, and two weeks later the Friday order stopped. A comparable lavash costs less at a rival chain. Refill sends him one personal code that brings his lavash down to the rival's public price, valid for 7 days. |
| **Trigger in the data** | Two conditions together. (1) A habit went quiet by the guest's own rhythm: at least 3 visits, and silent for longer than twice his usual gap. This rule is already in `routines.py`. (2) He is price-exposed: his usual dish costs at least 5% more (about 2,000 UZS on a lavash) than the cheapest comparable dish on public rival menus, or the restaurant raised its price in the 30 days before his last order. In network mode a third condition turns "probably" into "seen": (3) his hashed phone still orders in the same category at another network restaurant. |
| **Offer: who** | Guests who meet (1) and (2), can be reached through the restaurant's own bot or app, and agreed to receive offers. Guests with no price gap get no price offer. They go to scenario 6, and the bot asks them why they stopped (section B, option 2). |
| **Offer: what price** | His usual dish at the rival's public price minus one step of 1,000 UZS. Example with today's public prices (section C): a large beef lavash costs 40,000 UZS at MaxWay and 37,000 at Oqtepa Lavash. The code makes it 36,000: a discount of 4,000 UZS (10%), half the cost of a blanket 20%. Against Evos (42,000) MaxWay is already cheaper, so no price offer is sent. The gap is computed for the channel the guest uses: on Yandex Eats the same Oqtepa lavash costs 42,000. |
| **Offer: how big** | Never more than the gap, never more than 20% (the top level in `offers.py`), and never below the margin floor. If the gap is bigger than the cap, Refill sends the cap plus free delivery, or does not chase. |
| **Offer: why** | The discount pays for exactly what pushed him away. A blanket "-20% for everyone" pays the same to guests who never left. |
| **Expected effect** | No public controlled test exists for exactly this move. The nearest is a field experiment with 18,000 people: a coupon sent to people at a rival's location lifted purchases by under 0.5 points at 40% off and by about 3 points at 60% off, and by about 1 point once the rival answered with its own discount ([Dubé et al. 2017](https://doi.org/10.1287/mksc.2017.1042), [summary](https://www.chicagobooth.edu/review/do-aggressive-text-message-coupons-win-over-customers)). Win-back research in telecom finds that customers who left over price come back more often than those who left over service ([Kumar et al. 2015](https://doi.org/10.1509/jm.14.0107)), and that the best price to win back is low, then higher after the return ([Thomas et al. 2004](https://doi.org/10.1509/jmkr.41.1.31.25086)). Expect a few extra points of returning guests, not tens. Refill's current assumption is +2.5 to +4.5 points in the 7-day order chance (`offers.py`). |
| **How to measure** | Three groups chosen at random: no message, a generic 15% code, the price-match code. Result: ordered within 7 days, and margin kept after food cost and discount within 30 days. The local control is 50/50 under 2,000 eligible guests and 90/10 above; the 5% global control never gets anything. If price-match does not beat the generic code, the price-gap idea is wrong for this restaurant, and the report says so. |
| **Feasibility** | Conditions (1) and (2) run today on one restaurant plus public menus. Condition (3) needs rivals inside a Delever network and guest consent (sections B and D). In the demo it is simulated and labelled. |
| **Risks** | The guess is wrong (he left for another reason): the three-group test shows it. A price war: capped at the gap, margin floor, at most one price offer per guest in 30 days. Guests learn to go quiet to get a discount: the next two orders get no offer. The message must never name the rival or hint "we saw you". Most guests order through aggregators and cannot be messaged at all. |

Fields for scenario 1:

| Need | Delever field | Tool |
|---|---|---|
| Guest key | `client_id`, stored as a salted hash (`guest_ref`) | `get_branch_orders_with_products`, `search_orders` |
| Rhythm and silence | `created_at` per guest | `get_branch_orders_with_products` |
| Usual dish and price paid | `products[].product_id`, `products[].name`, `products[].price`, `products[].total_amount`, `products[].discount_price` | `get_branch_orders_with_products` |
| The restaurant's own price changes | `products[].price` per `product_id` over time; `price` now | `get_branch_orders_with_products`, `get_menu_products` |
| Can he be reached | `source` (bot, app, website against aggregator), `delivery_type` | `search_orders`, `get_branch_orders_with_products` |
| Discount habit | `discount_price`, `products[].discounts[].name` | `get_branch_orders_with_products` |
| Finished or cancelled | `status_id` | both |
| Rival price | Not in Delever. Public menus (section C) | new tool `price_watch` |
| Seen elsewhere | Not in one restaurant's data. A join on a hashed phone, done by Delever | network only |

### Notes on 2. Taste match (your "plov from two restaurants, offer from a third")

| | |
|---|---|
| **Story** | A guest ordered plov nine times in two months: five times from one restaurant, four from another. A third plov restaurant in the same network delivers to his area, and he has never tried it. He gets one message: a plov place near him, with a personal code for his first order. |
| **Trigger in the data** | The same dish family (plov) in at least 3 orders at each of 2 or more network restaurants in 60 days, so he already shops around for this dish. He has never ordered from the third restaurant. Its branch is close to the branches he orders from. He agreed to network offers. |
| **Fields** | `products[].name` mapped to a dish family (new tool `dish_family`), `created_at`, from `get_branch_orders_with_products`. A network key hashed from `client_phone_number`, computed by Delever. `get_branches.location` and `get_delivery_zones` for distance. The third restaurant's dish and price from `get_menu_products`. |
| **Offer: who** | Guests who already split this dish between two or more places. A guest loyal to one restaurant is left alone: taking him is the move that would turn restaurants against the network. |
| **Offer: what and how big** | A first-order code for the third restaurant's version of the dish: 20% off, capped at 15,000 UZS, or free delivery. The third restaurant sets the most it will pay for a new guest. For comparison, an aggregator takes its commission on every order, and this is paid once. |
| **Offer: why** | He has shown the taste and the habit of trying places. The message says "a plov place near you", never "we saw your orders at X and Y". |
| **Expected effect** | No public evidence exists on taste offers across restaurants. Inside one brand: at Rostic's, an offer on dishes from the guest's favourite category raised conversion by 1 point and the check by 3.3% against a control group ([Mindbox case](https://mindbox.ru/journal/cases/promo-rostics/)). Guests do shop around: loyalty members visit about 20 chains a year, the same as non-members ([Circana, via PMQ](https://www.pmq.com/restaurant-traffic-from-loyalty-programs-doubled-over-the-past-five-years-study-shows/)). For scale: a push or SMS to one-time buyers converts 5 to 8% in dark-kitchen cases without a control ([Secret Kitchen](https://mindbox.ru/journal/cases/reaktivacii-mobilnye-pushi-secret-kitchen/)). |
| **How to measure** | Half of the eligible guests get no message. Results: first order at the third restaurant within 14 days, a second order within 30 days (a first order bought with a discount is worth little if he never returns), and orders at the first two restaurants in both groups. The last number shows the donors what the move cost them. |
| **Feasibility** | Across restaurants: network only, and only for guests who opted in to network offers, so it starts from zero guests. Inside one restaurant it runs today: a guest who always orders lavash gets a personal offer on a dish that guests like him add (`patterns.py` already finds dish pairs). |
| **Risks** | The biggest business risk of all the scenarios: two paying clients' data sends their guest to a third (section D). The guest has no relationship with the third restaurant, so the sender must be Delever under the guest's own consent. Guests may find it intrusive. A third restaurant can buy first orders that never repeat. |

### Notes on 3. Quiet here, active elsewhere (your "usually orders from three restaurants, one is overdue")

| | |
|---|---|
| **Story** | A guest rotates between three restaurants: one about weekly, one every 10 days, one every two weeks. The third has not seen him for six weeks, while the other two saw him this week. The third restaurant sends its own guest a reminder of his usual dish an hour before his usual time. |
| **Trigger in the data** | The `restaurant` habit in `routines.py` with status `gap`: quiet at this restaurant by his own rhythm, and still ordering elsewhere in the network. Status `lapsed` means he stopped everywhere, which is scenario 6. |
| **Fields** | The scenario 1 fields, plus `get_restaurant.name` as the `restaurant` column, plus a network key hashed from `client_phone_number` by Delever. Refill never stores the phone. |
| **Offer: who** | The restaurant's own past guests with status `gap`. Each restaurant sees only "this guest of yours is still active: yes or no", never where. |
| **Offer: what and how big** | The network signal decides who and when, not the price. A reminder of the usual dish with 0 to 10% off, sent an hour before the usual time. No price comparison: the restaurant does not know where he went. |
| **Offer: why** | A guest who still orders food delivery is alive and reachable. A guest who stopped everywhere has often moved or changed habits, and a discount to him is mostly wasted. `offers.py` already assumes a dropped habit responds 1.2 times better than a lapsed guest. |
| **Expected effect** | No public test of the "still active elsewhere" signal exists. The parts are supported. Guests rotate: about 20 chains a year ([Circana, via PMQ](https://www.pmq.com/restaurant-traffic-from-loyalty-programs-doubled-over-the-past-five-years-study-shows/)), and 58% of delivery-app users use two or more apps (US survey, [CivicScience 2023](https://civicscience.com/doordash-leads-among-food-delivery-apps-partnership-with-roku-holds-potential/)). Timing by the guest's own cycle was worth more than choosing who gets what at an online grocer ([Khan, Lewis & Singh 2009](https://doi.org/10.1287/mksc.1090.0497)). Aiming at guests likely to respond, not at those most likely to leave, is what cut churn in field experiments ([Ascarza 2018](https://doi.org/10.1509/jmr.16.0163)). |
| **How to measure** | Local control inside each restaurant. Also compare the `gap` group with the `lapsed` group under the same offer: if `gap` guests do not respond better, the network signal adds nothing. |
| **Feasibility** | Needs Delever data across restaurants. The engine is built (`routines.py` network mode); the data is not there. Simulated in the demo. |
| **Risks** | Coverage: the key needs a phone, so aggregator-only guests are probably invisible (section B). Restaurants fear that their data helps rivals: the design in section D answers this. Small groups per restaurant give wide result ranges. |

### Notes on 4. Bad order, then silence (new)

| | |
|---|---|
| **Story** | A regular who orders every week waited 100 minutes for his last order instead of the usual 40. Ten days later he has not come back. The next morning after the bad order, Refill sends an apology and free delivery on his next order. |
| **Trigger in the data** | The guest's last order took far longer than usual (over 60 minutes, or 20 minutes over the branch's promised time) or was cancelled, and he has at least 2 earlier orders. Severe cases (over 90 minutes, or cancelled) are sent the next morning. Mild cases wait one rhythm and are sent only if he stays silent. |
| **Fields** | `get_order_report`: `total_time`, `vendor_ready_time_amount` (kitchen), `courier_delivered_time_amount` (courier), `status`, `created_at`, with the `customer_id` filter. `get_branches.delivery_time` for the promised minutes. `status_id` for cancelled orders. |
| **Offer: who and what** | An apology plus a service gift: free delivery or a free side dish worth 10,000 to 12,000 UZS. Not a percentage discount. The message says what went wrong ("your last order was late"). |
| **Offer: why** | He left because of service, so a price cut answers the wrong question. The report also shows the owner which branch and which hour produce late orders, which fixes the cause. |
| **Expected effect** | The best-supported scenario. After a late ride, Uber customers spent 5 to 10% less. A $5 credit sent right away raised spending: about +2% at Uber (1.5 million riders) and +12% over 28 days at Via (3,943 riders). An apology without money did nothing, and repeated apologies backfired ([Halperin et al.](https://doi.org/10.1093/ej/ueab062), [Cohen et al.](https://doi.org/10.1287/mnsc.2021.3991)). So the gift is the part that works. In Chinese meal delivery, later deliveries went with fewer future orders, as a correlation ([Mao et al.](https://ssrn.com/abstract=3469015)). Do not claim "a recovered guest becomes more loyal": a meta-analysis found no effect on repeat purchase ([de Matos et al. 2007](https://doi.org/10.1177/1094670507303012)). |
| **How to measure** | Among guests with a bad last order: half get the apology, half get nothing. Result: ordered within 14 days. The 150 planted decoys (late once, kept ordering) show how many would return anyway. |
| **Feasibility** | One restaurant's data, today. `get_order_report` is already on the read-only allowlist in `guard.py`, but `sync.py` does not read it yet. |
| **Risks** | The data does not say who cancelled (restaurant or guest); this must be checked on the real tenant. On aggregator orders the courier time may be missing, because the aggregator delivers. Guests may learn that complaints pay: one apology gift per guest in 60 days. |

### Notes on 5. Aggregator to own channel (new)

| | |
|---|---|
| **Story** | A guest orders the same combo every week through an aggregator. Each order costs the restaurant a commission. He used the restaurant's bot once, last spring. Refill invites him back to the bot with a small gift on his first order there. |
| **Trigger in the data** | At least 3 aggregator orders in the last 30 days, and at least one own-channel order ever (so he can be reached and has agreed). This is the `channel` habit in `routines.py`, where the loss is the commission, not the order. |
| **Fields** | `search_orders.source`, `delivery_type`, `payment_type` (the aggregator's name), `order_amount`. `get_menu_products.aggregators` (price per aggregator) against `price` (own). `get_sources`. The commission rate is not in Delever: the owner enters it. |
| **Offer: who and what** | Reachable aggregator regulars. A gift on the first own-channel order, worth less than the commission saved. Where the menu holds a real price gap between the aggregator and the bot, the message shows both prices. MaxWay's public menu holds almost none (section C), so for MaxWay the gift carries the offer. |
| **Offer: how big** | At 20% commission on an 80,000 UZS order, the restaurant saves 16,000 UZS per moved order. A gift of 5,000 to 8,000 UZS on the first own order pays back on that order. |
| **Offer: why** | It is the only scenario that makes money without a new order: the same order, a cheaper channel. It matches Delever's own pitch for own channels. |
| **Expected effect** | A Moscow restaurant group moved its own channels from 25% to 55% of delivery revenue with a loyalty program and a QR code handed over with each aggregator order. That is a before-and-after figure with no control ([Uryuk, Mindbox case](https://mindbox.ru/journal/cases/uryuk/)). Commission: about 15 to 30% globally ([McKinsey](https://www.mckinsey.com/industries/technology-media-and-telecommunications/our-insights/ordering-in-the-rapid-evolution-of-food-delivery)); 20 to 35% quoted for Yandex Eda in Kazakhstan ([Finratings](https://finratings.kz/news/15890-kazakhstantsam-pokazali-skolko-na-samom-dele-zabiraiut-servisy-dostavki-glovo-wolt-i-iandeks-eda/)); 30 to 35% claimed by Delever's CEO for Uzbekistan, who is an interested party ([The-Tech.media](https://the-tech.media/articles/delever-uz-startap-kotoryj-zanimaetsya-dostavkoj-edy-v-uzbekistane-i-kazahstane)). No published rate for Yandex Eats or Uzum Tezkor in Uzbekistan was found. `offers.py` assumes that 25% of offered orders move. |
| **How to measure** | Control group. Result: share of the guest's orders through own channels after 30 days, and his total orders, to check that orders moved and were not lost. |
| **Feasibility** | One restaurant's data, today. `offers.py` already has the `direct` goal and counts saved commission. Guests who never used an own channel can only be reached by a printed insert in the bag. |
| **Risks** | Aggregator contracts may forbid inserts or cheaper own prices: check MaxWay's contracts. The aggregator's delivery and discounts may matter more to the guest than the price. Fewer aggregator orders can lower the restaurant's ranking there. |

### Notes on 6. Lapsed guests, personal depth (your "lapsed guests", already built)

| | |
|---|---|
| **Story** | Three guests have all been silent for 30 days. One always paid full price: he gets a reminder with no discount. One orders only on promo days: he will come back on the next "1+1" anyway, so he gets the smallest code or none. One ordered twice in spring and never again: he gets nothing. |
| **Trigger in the data** | Silent everywhere for longer than twice the guest's own rhythm (status `lapsed`), instead of one fixed "N days" rule for everyone. |
| **Fields** | `client_id`, `created_at`, `order_amount`, `discount_price`, `products[].discounts[].name`, `source`. All from `get_branch_orders_with_products` and `search_orders`. |
| **Offer** | Per guest, the smallest of 0%, 10%, 15% and 20% that is expected to pay back, within the budget. Built in `offers.py`. |
| **Expected effect** | Mindbox cases with control groups, from this region. A churn SMS after 3 or more silent months brought +6.7% orders against control at a 16-city sushi delivery chain ([Mnogo Lososya](https://mindbox.ru/journal/cases/mnogolososya/)). At Kuper, a 10% code converted 1.2 times the no-message control and a 20% code 2.5 times, and choosing recipients by expected response cut the cost per returned customer by 25% ([Kuper](https://mindbox.ru/journal/cases/kuper/)). Rostic's cut codes from 20% to 18% and from 15% to 12% and lost no conversion ([Rostic's](https://mindbox.ru/journal/cases/promo-rostics/)). One retailer's mailing tool reported +77% where the control group showed +4.8% ([PlayAnalytic](https://workspace.ru/cases/kontrolnaya-gruppa-v-crm-rassylkah-kak-servis-rassylok-zavysil-effekt-v-16-raz-i-kak-eto-proverit/)). |
| **How to measure** | Built: local control, 5% global control, margin check, at most 2 messages a week per guest. |
| **Feasibility** | Today, on one restaurant. |
| **Risks** | Least new: Delever already has a "sleeping guest" trigger with a promo code. The value is who gets which depth, and the proof. |

### Notes on 7. Dish switch: "the lavash moved, the burger stayed" (new, cross-restaurant)

| | |
|---|---|
| **Story** | A guest still orders a burger from MaxWay every week. Until October most of those orders also had a lavash. Now the lavash line is gone from his MaxWay orders, and a lavash shows up in his orders at another restaurant. Refill adds one code to his next burger order: the lavash at the price he pays there. |
| **Trigger in the data** | A dish he had in at least half of his orders here goes quiet here while he keeps ordering here (the `dish` habit with status `gap` in `routines.py`). In the same weeks, the same dish family appears in his orders at another restaurant. |
| **Fields** | `products[].product_id`, `products[].name`, `products[].price`, `products[].quantity` and `created_at` from `get_branch_orders_with_products`, in both restaurants. A dish-family map (new tool `dish_family`). The cross-restaurant guest key from Delever. |
| **Offer** | The moved dish as an add-on to his usual order, at the other restaurant's public price minus 1,000 UZS. It is cheap for the restaurant: he is ordering anyway, so the basket only grows. `outreach.py` already has this message type ("add X to your next order"). |
| **Expected effect** | No public test of this exact move. Nearest: at Rostic's, an offer on dishes from the guest's favourite category raised conversion by 1 point and the check by 3.3% against control ([Mindbox case](https://mindbox.ru/journal/cases/promo-rostics/)). A partial switch is far more common than a full one: guests visit about 20 chains a year ([Circana, via PMQ](https://www.pmq.com/restaurant-traffic-from-loyalty-programs-doubled-over-the-past-five-years-study-shows/)). |
| **How to measure** | Control group. Result: the share of his orders here that contain the dish over the next 30 days, and the check size. |
| **Risks** | He may have tired of the dish here, with price playing no part. The decoy group in the spec (dropped the dish everywhere) must get no offer. |

### Notes on 8. Speed switch: "he left for the faster kitchen" (new, cross-restaurant)

| | |
|---|---|
| **Story** | A guest's last three MaxWay deliveries took about an hour. He moved to a restaurant that reaches him in 30 minutes. The prices are the same. A discount would answer the wrong question, so Refill sends free delivery with a timed pre-order, and tells the owner which branch loses regulars to faster kitchens. |
| **Trigger in the data** | He went quiet here and orders at another restaurant. His door-to-door time there is at least 15 minutes shorter than on his last orders here. The price gap on his dish is under 5%. |
| **Fields** | `total_time`, `vendor_ready_time_amount` (kitchen), `courier_delivered_time_amount` (courier), `pre_order` from `get_order_report` with the `customer_id` filter, in both restaurants. `branch_id`, `get_branches.location`, `get_branches.delivery_time`. |
| **Offer** | Free delivery, or a pre-order delivered at the time he chooses. No price cut. It is sent only after the branch's own times are back to normal, so he does not return to another slow order. |
| **Expected effect** | After a late ride, customers spent 5 to 10% less, and a small credit sent at once won it back ([Halperin et al.](https://doi.org/10.1093/ej/ueab062), [Cohen et al.](https://doi.org/10.1287/mnsc.2021.3991)). In meal delivery, later deliveries went with fewer future orders, as a correlation ([Mao et al.](https://ssrn.com/abstract=3469015)). |
| **How to measure** | Control group for the offer. For the owner: retention of regulars per branch against that branch's delivery minutes, before and after. |
| **Risks** | If the kitchen stays slow, the offer makes things worse. On aggregator orders the courier time may be missing. One restaurant's delivery times are another's business data: the owner sees "faster elsewhere", never the other restaurant's minutes. |

### Notes on 9. Share slip: "he is splitting" (new, cross-restaurant)

| | |
|---|---|
| **Story** | A guest gave MaxWay four of his five fast-food orders a month. Over six weeks it became two of five. He never went silent, so no "sleeping guest" rule fires. Refill catches him now, while a small nudge still works. |
| **Trigger in the data** | His total orders in the category stay level (within 20%), and this restaurant's share of them falls by 30 points or more against the six weeks before. He is still active here. |
| **Fields** | `created_at` and `order_amount` per order in each restaurant, the `restaurant` column, and the cross-restaurant guest key. Dish families define the category. |
| **Offer** | A reward on his second order within 14 days (free fries, or 10% off that order). It pays for coming back twice, which is the habit being lost. |
| **Expected effect** | No public test of this exact move. The chance of an order falls the longer a guest stays away, so earlier contact is cheaper ([Neslin et al. 2013](https://doi.org/10.1007/s11747-012-0312-7)). Share is movable: a brand gets 8% of its loyalty members' visits against 4% for non-members ([Circana, via PMQ](https://www.pmq.com/restaurant-traffic-from-loyalty-programs-doubled-over-the-past-five-years-study-shows/)). |
| **How to measure** | Control group. Result: this restaurant's share of his orders over the next 30 days. No single restaurant can measure this number; only the network can. |
| **Risks** | Every member defends its share against every other, and the guest gets a message from each: one network cap per guest (section D). People whose total orders fell everywhere are not slipping away; they eat out less. |

### Notes on 10. Promo raid: "tourist or defector?" (new, cross-restaurant)

| | |
|---|---|
| **Story** | A rival runs "1+1" for a week, and 400 MaxWay regulars order there once. Most of them come back by themselves, so Refill sends them nothing. The few who order there a second time at full price get an offer. |
| **Trigger in the data** | Step 1: his first-ever order at another restaurant carries a discount, during a week when that restaurant's discounted orders spike. He is marked "tourist" and nothing is sent. Step 2: a second order there within 14 days with no discount, while he is overdue here. He is marked "defecting". |
| **Fields** | `discount_price`, `products[].discounts[].name`, `created_at`, `order_amount` from `get_branch_orders_with_products` in both restaurants. `patterns.py` already detects promo spikes inside one restaurant. |
| **Offer** | Tourists: none. Defectors: the price-switch or dish-switch offer (scenarios 1 and 7). |
| **Expected effect** | Supports waiting: Beijing delivery coupons raised daily spend by 12% while they ran, and the groups converged fully afterwards ([Chen et al. 2026](https://arxiv.org/abs/2507.01365)). A rival's answering discount erased most of a conquest coupon's effect ([Dubé et al. 2017](https://doi.org/10.1287/mksc.2017.1042)). Badly aimed retention offers raised churn in a field experiment ([Ascarza 2018](https://doi.org/10.1509/jmr.16.0163)). |
| **How to measure** | Three groups: no message; a message to everyone who tried the rival; a message only to second-order guests. Result: cost per guest kept after 30 days. |
| **Risks** | Waiting loses a few guests who would have stayed with a quick offer. The owner must never see the rival's promo results, only his own guests' flags. |

### Notes on 11. Trade-down: "he moved to a cheaper plate" (new, cross-restaurant)

| | |
|---|---|
| **Story** | A guest used to order 58,000 UZS combos. Now his orders, everywhere, are single items around 35,000, and most are at a cheaper place. His taste did not change; his budget did. A percentage off a combo he no longer buys will not bring him back. Refill shows him what MaxWay sells in his new range: the medium lavash at 35,000. |
| **Trigger in the data** | His average check across all restaurants fell by 25% or more over six weeks, his orders moved toward cheaper items or a cheaper restaurant, and he is quiet or slipping here. |
| **Fields** | `order_amount`, `products[].price`, `products[].name` in each restaurant. `get_menu_products` for this restaurant's items in his new price range. |
| **Offer** | An existing item or small set in his new price range, with no discount. This is "see what price he moved to" taken literally. |
| **Expected effect** | No public test of this exact move. The setting is real: 29% of US foodservice visits now come with a deal, the highest share in 50 years ([Circana, via Restaurant Business](https://www.restaurantbusinessonline.com/financing/huge-percentage-us-consumers-are-dining-deal)). A value item keeps its margin; a discount on the old combo does not. |
| **How to measure** | Control group. Result: orders here within 14 days, and margin per order. |
| **Risks** | Showing a cheaper item to a guest who would have bought the combo. The offer goes only to guests whose check already fell everywhere. |

