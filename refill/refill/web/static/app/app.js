// Refill: the restaurant manager's app. Static single-page app, hash routes, no build step.
// Data: /api/app/* (docs/web-app-api.md); until an endpoint answers, ./mock/*.json (console says so).
import {esc, d0, addDays, timeline, resultBars, ciRange, forest} from './charts.js';
import {md} from './md.js';
import * as mock from './mock.js';

// ================================================================== dictionary (uz default, ru, en)
const I18N = {
  uz: {
    nav_today: 'Bugun', nav_scenarios: 'Ssenariylar', nav_campaigns: 'Kampaniyalar', nav_chat: 'Agent bilan suhbat', nav_settings: 'Sozlamalar',
    badge_sim: 'Simulyatsiya', badge_dry: 'Sinov rejimi', menu: 'Menyu', close: 'Yopish',
    sim_banner: 'Simulyatsiya qilingan tarmoq: restoranlar, mehmonlar va raqamlar o\'ylab topilgan.',
    data_period: 'Ma\'lumot: {from} – {to}', agent_on: 'Agent ulangan', agent_off: 'Agent: faqat ma\'lumotdan javob',
    side_dry: 'Sinov rejimi: mehmonlarga hech narsa yuborilmaydi.', loading: 'Yuklanmoqda…',
    err_title: 'Ma\'lumotni yuklab bo\'lmadi', retry: 'Yana urinish', no_data_h: 'Hali ma\'lumot yo\'q',
    no_data_p: 'Delever ulangandan keyin mehmonlaringiz shu yerda ko\'rinadi.',
    som: 'so\'m', mln: 'mln', mlrd: 'mlrd', pp: 'f.p.', per_month: 'oyiga', guests: 'mehmon',
    hello_morning: 'Xayrli tong', hello_day: 'Xayrli kun', hello_evening: 'Xayrli kech',
    today_sub: 'Kim jim bo\'lib qoldi, nega va ularni qanday yana jalb qilish mumkin: bugungi reja shu yerda.', as_of: '{d} holatiga',
    kpi_at_stake: 'Xavf ostidagi pul', kpi_at_stake_n: 'oyiga, jim bo\'lgan doimiy mehmonlardan',
    kpi_guests: 'Yana jalb qilsa bo\'ladigan mehmonlar', kpi_guests_n: 'yana {n} tasi ta\'tilda: kutamiz',
    kpi_kept: 'Saqlab qolingan pul', kpi_kept_n: 'nazorat guruhiga nisbatan o\'lchangan',
    kpi_campaigns: 'Tasdiqlangan kampaniyalar', kpi_campaigns_n: 'sinov rejimida, hech narsa yuborilmagan',
    actions_title: 'Hozir nima qilish kerak', actions_sub: 'Eng ko\'p pul turgan uchta sabab. Bir bosishda kampaniya qoralamasi tayyor bo\'ladi.',
    plan_this: 'Kampaniya rejalash', planning: 'Rejalanmoqda…', budget_x: 'Byudjet: {v}', reachable_x: 'mehmon · {n} tasiga yoza olamiz',
    at_stake_m: 'oyiga xavf ostida', offer: 'Taklif', brief_title: 'Ertalabki xulosa', brief_from: 'Refill agentidan', ask_agent: 'Agentdan so\'rash',
    lr_title: 'Oxirgi o\'lchangan natija', lr_lift: 'taklif olganlar nazorat guruhidan ko\'proq buyurtma berdi', lr_kept: 'saqlab qolindi',
    lr_proven: '{p} / {n} ssenariyda isbotlandi', lr_open: 'Kampaniyani ochish', lr_none_h: 'Hali natija yo\'q',
    lr_none_p: 'Kampaniyani tasdiqlang: 7 kundan keyin natija nazorat guruhiga nisbatan shu yerda chiqadi.', lr_draft: 'Tasdiqlashni kutayotgan qoralama bor.',
    sc_title: 'Yetti ssenariy', sc_sub: 'Refill har bir jim bo\'lib qolgan mehmon haqida uchta savol beradi va har biriga o\'z taklifini tayyorlaydi yoki hech narsa yubormaydi.',
    sc_total: 'Jami {g} mehmon, oyiga {m}. Har bir kichik guruhning bir qismi hech narsa olmaydi: natijani shu bilan o\'lchaymiz.',
    q_rival: 'Raqobatchiga o\'tdimi?', q_life: 'Hayoti o\'zgardimi?', q_us: 'Biz nimanidir o\'zgartirdikmi?', n_scen: '{n} ssenariy',
    legend_here: 'bu yerdagi buyurtma', legend_else: 'boshqa joyda (nomi aytilmaydi)', legend_big: 'katta nuqta = katta buyurtma',
    lane_here: 'bu yerda', lane_else: 'boshqa joyda', row_recent: 'so\'nggi 90 kun', row_year: 'bir yil oldin', tl_today: 'bugun',
    tl_aria: 'Bitta misol mehmonning buyurtmalari vaqt bo\'yicha',
    ev_price: 'narxingiz {a} → {b}', ev_stop: '{dish} stop-listda', ev_due: 'katta buyurtma vaqti', band_break: 'ta\'til', band_ny: 'Yangi yil',
    sc_reach: 'mehmon · {n} tasiga yetib boramiz', sc_money: 'oyiga xavf ostida', sc_money_away: 'oyiga, ta\'tildan keyin', sc_money_new: 'oyiga palovga sarflaydi',
    sc_hold: 'mehmon kutishda', sc_new: 'yangi mehmon taklif qilinadi', example_guest: 'Misol mehmon', code: 'promokod', sends: 'yuboriladi: {d}',
    msg_label: 'Telegram xabari', no_send: 'Hech narsa yuborilmaydi: u yerga hech bir filial yetkazmaydi.',
    result_7d: '7 kundan keyin', simulated_small: 'simulyatsiya', with_offer: 'taklif bilan', control: 'nazorat', proven: 'isbotlandi',
    not_proven: 'hali isbot yo\'q (guruh kichik)', lift: 'Samara', kept: 'saqlab qolindi', res_after: 'Natija simulyatsiya qilingan haftadan keyin.',
    held_text: '{n} mehmon kutishda: ta\'tilda hech narsa yuborilmadi. Faqat {p} buyurtma berdi, demak haqiqatan uzoqda. Chegirmada {v} tejaldi. Xush kelibsiz xabarlari: {d}.',
    held_short: '{n} mehmon kutishda: ta\'tilda hech narsa yuborilmadi; faqat {p} buyurtma berdi; chegirmada {v} tejaldi.',
    for_owner: 'Egasi uchun:', see_guests: 'Mehmonlar ro\'yxati', network_title: 'Tarmoq: 6 restoran (hammasi simulyatsiya)',
    nt_rest: 'Restoran', nt_type: 'Turi', nt_branches: 'Filial', nt_orders: 'Buyurtma, 90 kun', nt_guests: 'Mehmon', nt_price: 'Narx, bizga nisbatan',
    nt_home: 'Refill shu yerda ishlaydi', nt_other: 'boshqa oshxona', t_fast: 'fast-fud', t_plov: 'osh markazi',
    ex_12: 'Boshqa shaharga ko\'chganlar: hech narsa yubormaymiz, oyiga {m} halol hisobdan chiqariladi.',
    ex_2: '{s} uchun: rozilik bergan {e} yaqin mehmon · {b} tasi rozilik bermagan · {o} tasi juda uzoq. Boshqa restoranlar nomi aytilmaydi.',
    dr_sub: '{n} mehmon · pul bo\'yicha eng yuqori {k} tasi', dr_privacy: 'Faqat taxallusli ID. Refill mehmonlarning ismi va telefonini saqlamaydi.',
    dr_empty: 'Bu ssenariyda mehmon topilmadi.', reach_telegram: 'Telegram', reach_app: 'ilova', reach_sms: 'SMS', reach_network: 'hamkor tarmog\'i', reach_none: 'kanal yo\'q',
    sc_1: 'Narx sababli ketgan', sc_2: 'Ta\'mi mos mehmon', sc_3: 'Bu yerda jim, boshqa joyda faol', sc_12: 'Ko\'chgan, ketmagan',
    sc_16: 'Yo\'qolgan taom', sc_14: 'Katta dasturxon', sc_21: 'Ta\'tilda, ketmagan',
    why_1: 'Bu yerda to\'xtadi; shu taomni raqibdan arzonroq olyapti.', why_2: 'Ikki joydan palov oladi, yetkazib bera oladigan uchinchisidan hech qachon.',
    why_3: 'O\'z ritmiga ko\'ra kechikdi, lekin boshqa joylarda buyurtma berishda davom etyapti.', why_12: 'Uyini ko\'chirdi; yangi manzilga boshqa filialimiz yetkazib bera oladi.',
    why_16: 'Odatdagi taomi odatdagi vaqtda stop-listda edi.', why_14: 'Oyiga bir marta katta buyurtma beradi; navbatdagisi yaqin. Yangi yil dasturxonlari 29–30-dekabrda yopiladi.',
    why_21: 'Talabalar qishki ta\'tilda: kutamiz, ta\'tildan keyin xush kelibsiz deymiz.',
    off_1: 'Taomi raqib narxidan 1 000 so\'m arzon; 7 kundan keyin ikkinchi qadam.', off_2: 'Yangi restoranda birinchi buyurtma uchun promokod (faqat rozilik bilan).',
    off_3: 'Odatdagi taomi, odatdagi vaqtidan bir soat oldin.', off_12: 'Eng yaqin filialdan bepul yetkazib berish, taomga chegirmasiz.',
    off_16: 'Avval «yana bor» xabari; promokod faqat ikkinchi qadamda.', off_14: '150 000 so\'mdan oldindan buyurtmaga 15 000 so\'m chegirma.', off_21: 'Hozir hech narsa; 18-yanvarda xush kelibsiz.',
    ok_price: '{product} {price} (keyin {price2}, so\'ng to\'xtaymiz)', ok_price1: '{product} {price}', ok_first: 'Birinchi buyurtma: {product} {price}',
    ok_usual: '{product}: −{pct} chegirma', ok_delivery: 'Bepul yetkazib berish: {branch}', ok_back: '«Yana bor» xabari, promokodsiz',
    ok_preorder: '{min}dan katta oldindan buyurtmaga {gift} chegirma', ok_hold: '{until}gacha kutamiz, {back}da xush kelibsiz', ok_reminder: 'Eslatma, chegirmasiz',
    lad_now: 'hozir', lad_7d: '7 kun buyurtma bo\'lmasa', lad_still: 'baribir bo\'lmasa', lad_friday: 'keyingi juma {t}',
    act_stop: 'to\'xtaymiz: boshqa taklif yo\'q', act_back: 'yana bor (kodsiz)', act_stop_dearer: 'to\'xtaymiz: u yerda qimmatroq to\'laydi, kod behuda',
    act_hold: 'kutamiz: ta\'tilda xarajat yo\'q', act_welcome: 'xush kelibsiz, bepul yetkazib berish',
    grp_price_ladder: 'narx zinapoyasi', grp_rival_dearer_reminder: 'faqat eslatma (raqib qimmatroq)', grp_match: 'yaqin, rozilik bergan',
    grp_near_branch: 'boshqa filial yaqin', grp_out_of_reach: 'yetkazib bo\'lmaydi', grp_other_city: 'boshqa shaharda', grp_silent: 'jim',
    grp_to_rival: 'raqibdan olyapti', grp_new_year: 'Yangi yil dasturxoni', grp_two_rhythms: 'katta + kichik buyurtmalar', grp_big_elsewhere: 'katta buyurtma boshqa joyda',
    grp_left_early: 'allaqachon ketgan', grp_still_here: 'hali shu yerda',
    cp_title: 'Kampaniyalar', cp_sub: 'Qoralama → tasdiqlangan → o\'lchangan. Har bir kampaniyada nazorat guruhi bor: natija taxmin emas, o\'lchov.',
    cp_new: 'Yangi kampaniya', st_all: 'Hammasi', st_draft: 'Qoralama', st_approved: 'Tasdiqlangan', st_measured: 'O\'lchangan',
    col_campaign: 'Kampaniya', col_scen: 'Ssenariylar', col_budget: 'Byudjet', col_offers: 'Taklif', col_control: 'Nazorat', col_expected: 'Kutilgan foyda',
    col_result: 'Natija', col_status: 'Holat', res_wait_short: '7 kundan keyin', cp_empty_h: 'Hali kampaniya yo\'q', cp_empty_p: 'Bugungi sahifadan yoki «Yangi kampaniya» tugmasidan birinchisini rejalang.',
    cp_of: '{d} kampaniyasi', back_campaigns: 'Kampaniyalar', approve: 'Tasdiqlash (sinov)', approving: 'Tasdiqlanmoqda…', download: 'Yuborish ro\'yxati (CSV)',
    approved_toast: 'Tasdiqlandi. Sinov rejimi: hech narsa yuborilmadi.',
    dry_note: 'Sinov rejimi: mehmonlarga hech narsa yuborilmadi. Yuborish ro\'yxati tayyor: kodlar, vaqt va matnlar.', approved_at: 'tasdiqlangan: {d}',
    measured_note: 'Natija nazorat guruhiga nisbatan o\'lchandi: {p} / {n} ssenariyda samara isbotlandi.',
    k_treated: 'Taklif oladi', k_treated_n: 'mehmon, har biriga o\'z taklifi', k_control: 'Nazorat guruhi', k_control_n: 'hech narsa olmaydi: {p} · samarani o\'lchash uchun',
    k_held: 'Kutishda', k_held_n: 'ta\'tildagi talabalar, keyin xush kelibsiz', k_expected: 'Kutilgan foyda', k_expected_n: 'oraliq {a} … {b}',
    k_spend: 'Chegirmaga sarf', k_spend_n: '{b} byudjetdan',
    res_title: 'Natija: nazorat guruhiga nisbatan', res_sub: 'Yuborilgandan 7 kun keyin · simulyatsiya qilingan javoblar', res_ordered: 'Buyurtma berganlar ulushi',
    res_lift: 'Qo\'shimcha samara', res_ci: '95% oraliq: {a} … {b}', res_ci_est: '95% oraliq (umumiy guruh bo\'yicha): {a} … {b}', res_kept: 'Saqlab qolingan pul', res_kept_n: 'chegirmalar ayirilgandan keyin',
    res_by: 'Ssenariylar bo\'yicha samara, 95% oraliq bilan', no_effect: '0 = samara yo\'q', res_wait_h: 'Natija 7 kundan keyin',
    res_wait_p: '{c} mehmon hech narsa olmaydi. Ularni taklif olganlar bilan solishtirib, samarani aniq o\'lchaymiz.',
    by_title: 'Ssenariylar bo\'yicha', col_sc: 'Ssenariy', col_spend: 'Kutilgan sarf', col_gain: 'Kutilgan foyda', col_lift: 'Samara', total: 'Jami', held_n: '{n} kutishda',
    offers_title: 'Takliflar', offers_sub: 'Dastlabki {n} tasi. To\'liq ro\'yxat CSV faylida.', col_guest: 'Mehmon', col_offer: 'Taklif', col_code: 'Promokod', col_send: 'Yuborish', col_message: 'Xabar',
    rules_title: 'Qoidalar', rule_send_window: 'Yuborish vaqti', rule_consent: 'Rozilik', rule_frequency_cap: 'Chastota', rule_margin_floor: 'Marja chegarasi', rule_dry_run: 'Sinov rejimi',
    yes: 'ha', no: 'yo\'q',
    nf_title: 'Yangi kampaniya', nf_sub: 'Refill har bir mehmon uchun taklif tanlaydi va byudjetdan chiqmaydi.', nf_budget: 'Byudjet', nf_budget_h: 'Chegirmalarga sarflanadigan eng ko\'p summa. Oylik chegara: {m}.',
    nf_sc: 'Qaysi ssenariylar', nf_sc_h: 'Hech biri belgilanmasa, hammasi olinadi.', nf_maxd: 'Eng katta chegirma', nf_rem: 'faqat eslatma',
    nf_submit: 'Kampaniyani rejalash', nf_wait: 'Reja tuzilmoqda: har bir mehmonga taklif tanlanmoqda…',
    nf_note: 'Har bir ssenariyda nazorat guruhi avtomatik ajratiladi. Hech narsa yuborilmaydi: avval siz tasdiqlaysiz.',
    ch_title: 'Agent bilan suhbat', ch_sub: 'Mehmonlar, ssenariylar va kampaniyalar haqida oddiy so\'zlar bilan so\'rang.', ch_new: 'Yangi suhbat',
    ch_empty_h: 'Refill agentiga savol bering', ch_empty_p: 'Agent sizning ma\'lumotlaringizni o\'qiydi va raqamlar bilan javob beradi. U hech narsa yubormaydi va o\'zgartirmaydi.',
    ch_placeholder: 'Savolingizni yozing…', ch_send: 'Yuborish', ch_working: 'Ishlayapman…', ch_hint: 'Enter: yuborish · Shift+Enter: yangi qator',
    ch_s1: 'Mehmonlar nega jim bo\'lib qoldi?', ch_s2: 'Qaysi ssenariyda eng ko\'p pul turibdi?', ch_s3: '2 mln so\'m byudjet bilan nima qilay?', ch_s4: 'Oxirgi kampaniya natijasi qanday?',
    set_title: 'Sozlamalar', set_sub: 'Byudjet, cheklovlar va ulanishlar.', g_limits: 'Byudjet va cheklovlar', g_limits_sub: 'Refill har bir rejani shu qoidalar ichida tuzadi.',
    f_budget: 'Oylik byudjet', f_budget_h: 'Bir oyda chegirmalarga eng ko\'p shuncha sarflanadi.', f_maxd: 'Eng katta chegirma', f_maxd_h: 'Hech bir taklif bundan katta chegirma bermaydi.',
    f_margin: 'Marja chegarasi', f_margin_h: 'Chegirmadan keyin ham taom marjasi bundan pastga tushmaydi.', f_freq: 'Xabarlar oralig\'i', f_freq_h: 'Bitta mehmonga {n} kunda bittadan ko\'p xabar yuborilmaydi.',
    days: 'kun', f_window: 'Yuborish vaqti', f_window_h: 'Qonun bo\'yicha: faqat 09:00 dan 18:00 gacha. O\'zgartirib bo\'lmaydi.', f_control: 'Nazorat guruhi',
    f_control_h: 'Shuncha mehmon hech narsa olmaydi: natija shu bilan isbotlanadi.', f_channels: 'Kanallar', ch_telegram: 'Telegram bot', ch_sms: 'SMS',
    ch_telegram_h: 'Restoraningiz boti orqali', ch_sms_h: 'Faqat bot bo\'lmasa', save: 'Saqlash', saving: 'Saqlanmoqda…', saved: 'Saqlandi',
    g_delever: 'Delever\'ni ulash', signin_btn: 'Delever orqali kirish', signin_wait: 'Delever tasdig\'ini kutmoqda',
    signin_note: 'Bir tugma: odatdagi Delever login bilan kirasiz va faqat o\'qish uchun ruxsat berasiz. Delever tasdiqlagach ishga tushadi.', delever_pilot: 'Pilot: restoraningizni Delever bilan biz o\'zimiz ulaymiz. Parol kerak emas.',
    delever_on: 'Ulangan', delever_sim: 'Hozir simulyatsiya ma\'lumoti ko\'rsatilmoqda', f_rest: 'Restoran', f_contact: 'Ism', f_phone: 'Telefon',
    send_request: 'Ulashni so\'rash', request_sent: 'So\'rov qabul qilindi. Tez orada bog\'lanamiz.', req_error: 'Restoran nomi va telefonni kiriting.',
    g_pay: 'To\'lov', pay_click: 'Click orqali obuna', soon: 'tez orada', pay_note: 'Hozircha pilot bepul.',
    g_privacy: 'Maxfiylik', privacy_text: 'Refill mehmonlarning ismi va telefonini saqlamaydi: faqat taxallusli ID. Sizning tasdig\'ingizsiz hech narsa yuborilmaydi.',
    k_chance: 'foyda ehtimoli {p}', k_extra: 'Qo\'shimcha buyurtmalar', k_extra_n: 'nazoratga nisbatan, oraliq {a} … {b}',
    fc_note: '{n} mehmon bu safar o\'tkazib yuborildi: oxirgi 7 kunda ularga tasdiqlangan taklif ketgan.',
    sc_net: 'Butun tarmoqda: {g} mehmon · oyiga {m}', sc_other: 'Bu ssenariy tarmoqdagi {s} uchun: {g} mehmon, oyiga {m}. Sizning mehmonlaringiz emas.',
    tool_delever_scenarios: 'Yetti ssenariyni tekshiryapman', tool_delever_scenario_guests: 'Mehmonlarni topyapman', tool_delever_switch_card: 'Bitta mehmonni bu yerda va boshqa joyda solishtiryapman', tool_delever_price_gap: 'Narxlarni solishtiryapman', tool_delever_plan_offers: 'Byudjet ichida shaxsiy takliflarni rejalayapman', tool_delever_measure: 'Nazorat guruhiga nisbatan o\'lchayapman', tool_delever_send_list: 'Yuborish ro\'yxatini tayyorlayapman', tool_delever_status: 'Ma\'lumot holatini o\'qiyapman', tool_delever_patterns: 'Qonuniyatlarni qidiryapman', tool_delever_segments: 'Mehmonlarni guruhlayapman', tool_delever_routines: 'Mehmonlar odatlarini tekshiryapman', tool_delever_guest_routines: 'Bitta mehmon odatlarini o\'qiyapman', tool_delever_explain_guest: 'Bitta mehmonni tushuntiryapman', tool_delever_quiet_windows: 'Jim soatlarni topyapman', tool_delever_schema: 'Ma\'lumot tuzilishini o\'qiyapman', tool_list_skills: 'Usulni tanlayapman', tool_load_skill: 'Usulni o\'qiyapman', tool_guardrails: 'Qoidalarni tekshiryapman',
    err_generic: 'Xatolik yuz berdi',
  },
  ru: {
    nav_today: 'Сегодня', nav_scenarios: 'Сценарии', nav_campaigns: 'Кампании', nav_chat: 'Чат с агентом', nav_settings: 'Настройки',
    badge_sim: 'Симуляция', badge_dry: 'Тестовый режим', menu: 'Меню', close: 'Закрыть',
    sim_banner: 'Симулированная сеть: рестораны, гости и цифры выдуманы.',
    data_period: 'Данные: {from} – {to}', agent_on: 'Агент на связи', agent_off: 'Агент: ответы только по данным',
    side_dry: 'Тестовый режим: гостям ничего не отправляется.', loading: 'Загрузка…',
    err_title: 'Не удалось загрузить данные', retry: 'Повторить', no_data_h: 'Данных пока нет', no_data_p: 'После подключения Delever здесь появятся ваши гости.',
    som: 'сум', mln: 'млн', mlrd: 'млрд', pp: 'п.п.', per_month: 'в месяц', guests: 'гостей',
    hello_morning: 'Доброе утро', hello_day: 'Добрый день', hello_evening: 'Добрый вечер',
    today_sub: 'Кто из гостей замолчал, почему и как их вернуть: план на сегодня.', as_of: 'на {d}',
    kpi_at_stake: 'Деньги под риском', kpi_at_stake_n: 'в месяц, от замолчавших постоянных гостей',
    kpi_guests: 'Гостей можно вернуть', kpi_guests_n: 'ещё {n} на каникулах: ждём',
    kpi_kept: 'Удержано денег', kpi_kept_n: 'измерено против контрольной группы',
    kpi_campaigns: 'Одобренные кампании', kpi_campaigns_n: 'в тестовом режиме, ничего не отправлено',
    actions_title: 'Что сделать сейчас', actions_sub: 'Три причины, где больше всего денег. Один клик, и черновик кампании готов.',
    plan_this: 'Запланировать', planning: 'Планирую…', budget_x: 'Бюджет: {v}', reachable_x: 'гостей · {n} доступны для сообщения',
    at_stake_m: 'в месяц под риском', offer: 'Предложение', brief_title: 'Утренняя сводка', brief_from: 'от агента Refill', ask_agent: 'Спросить агента',
    lr_title: 'Последний измеренный результат', lr_lift: 'гости с предложением заказали чаще контрольной группы', lr_kept: 'удержано',
    lr_proven: 'доказано в {p} из {n} сценариев', lr_open: 'Открыть кампанию', lr_none_h: 'Результата пока нет',
    lr_none_p: 'Одобрите кампанию: через 7 дней здесь появится результат против контрольной группы.', lr_draft: 'Есть черновик, ждёт одобрения.',
    sc_title: 'Семь сценариев', sc_sub: 'Refill задаёт три вопроса о каждом замолчавшем госте и готовит для каждого своё предложение, или ничего не отправляет.',
    sc_total: 'Всего {g} гостей, {m} в месяц. Часть каждой небольшой группы ничего не получает: так мы измеряем результат.',
    q_rival: 'Ушёл к конкуренту?', q_life: 'Изменилась жизнь?', q_us: 'Мы что-то изменили?', n_scen: 'сценариев: {n}',
    legend_here: 'заказ у нас', legend_else: 'заказ в другом месте (без названия)', legend_big: 'крупная точка = большой заказ',
    lane_here: 'у нас', lane_else: 'в других', row_recent: 'последние 90 дней', row_year: 'год назад', tl_today: 'сегодня',
    tl_aria: 'Заказы одного гостя-примера во времени',
    ev_price: 'ваша цена {a} → {b}', ev_stop: '{dish} в стоп-листе', ev_due: 'время большого заказа', band_break: 'каникулы', band_ny: 'Новый год',
    sc_reach: 'гостей · {n} доступны', sc_money: 'в месяц под риском', sc_money_away: 'в месяц, когда вернутся', sc_money_new: 'в месяц тратят на плов',
    sc_hold: 'гостей на паузе', sc_new: 'новых гостей пригласим', example_guest: 'Пример гостя', code: 'промокод', sends: 'отправка: {d}',
    msg_label: 'Сообщение в Telegram', no_send: 'Ничего не отправляем: туда не доставляет ни один филиал.',
    result_7d: 'Через 7 дней', simulated_small: 'симуляция', with_offer: 'с предложением', control: 'контроль', proven: 'доказано',
    not_proven: 'пока не доказано (мало гостей)', lift: 'Прирост', kept: 'удержано', res_after: 'Результат после симулированной недели.',
    held_text: '{n} гостей на паузе: на каникулах ничего не отправляли. Заказали лишь {p}, значит, они правда в отъезде. Сэкономлено {v} на скидках. Приветствия уйдут {d}.',
    held_short: '{n} гостей на паузе: на каникулах ничего не отправляли; заказали лишь {p}; сэкономлено {v} на скидках.',
    for_owner: 'Для владельца:', see_guests: 'Список гостей', network_title: 'Сеть: 6 ресторанов (все симулированы)',
    nt_rest: 'Ресторан', nt_type: 'Тип', nt_branches: 'Филиалы', nt_orders: 'Заказы, 90 дней', nt_guests: 'Гости', nt_price: 'Цены относительно нас',
    nt_home: 'здесь работает Refill', nt_other: 'другая кухня', t_fast: 'фастфуд', t_plov: 'плов-центр',
    ex_12: 'Переехали в другой город: ничего не шлём, {m} в месяц честно списываем.',
    ex_2: 'Для {s}: {e} гостей рядом, давших согласие · {b} без согласия · {o} слишком далеко. Другие рестораны не называются.',
    dr_sub: '{n} гостей · топ-{k} по деньгам', dr_privacy: 'Только псевдонимные ID. Refill не хранит имена и телефоны гостей.',
    dr_empty: 'В этом сценарии гостей нет.', reach_telegram: 'Telegram', reach_app: 'приложение', reach_sms: 'SMS', reach_network: 'партнёрская сеть', reach_none: 'нет канала',
    sc_1: 'Ушёл из-за цены', sc_2: 'Совпадение вкуса', sc_3: 'Здесь молчит, там заказывает', sc_12: 'Переехал, а не ушёл',
    sc_16: 'Пропавшее блюдо', sc_14: 'Большой стол', sc_21: 'Уехал, а не ушёл',
    why_1: 'Перестал заказывать у нас; берёт то же блюдо у конкурента дешевле.', why_2: 'Берёт плов в двух местах, но никогда в третьем, которое к нему доставляет.',
    why_3: 'Пропустил свой обычный ритм у нас, но заказывает в других местах.', why_12: 'Переехал; на новый адрес доставляет другой наш филиал.',
    why_16: 'Привычное блюдо было в стоп-листе в привычное время.', why_14: 'Раз в месяц делает большой заказ; следующий скоро. Новогодние столы закрываются 29–30 декабря.',
    why_21: 'Студенты на зимних каникулах: ждём и встречаем, когда вернутся.',
    off_1: 'Блюдо на 1 000 сум дешевле, чем у конкурента; второй шаг через 7 дней.', off_2: 'Промокод на первый заказ в новом ресторане (только с согласием).',
    off_3: 'Привычное блюдо за час до обычного времени заказа.', off_12: 'Бесплатная доставка из ближайшего филиала, без скидки на блюдо.',
    off_16: 'Сначала «снова в меню»; промокод только вторым шагом.', off_14: '15 000 сум скидки на предзаказ от 150 000.', off_21: 'Сейчас ничего; 18 января: «с возвращением».',
    ok_price: '{product} за {price} (потом {price2}, затем стоп)', ok_price1: '{product} за {price}', ok_first: 'Первый заказ: {product} за {price}',
    ok_usual: '−{pct} на {product}', ok_delivery: 'Бесплатная доставка: {branch}', ok_back: '«Снова в меню», без промокода',
    ok_preorder: '{gift} скидки на предзаказ от {min}', ok_hold: 'Пауза до {until}, {back}: «с возвращением»', ok_reminder: 'Напоминание, без скидки',
    lad_now: 'сейчас', lad_7d: 'если 7 дней без заказа', lad_still: 'если заказа всё нет', lad_friday: 'в следующую пятницу {t}',
    act_stop: 'стоп: больше предложений нет', act_back: 'снова в меню (без кода)', act_stop_dearer: 'стоп: там платят больше, код не нужен',
    act_hold: 'пауза: без затрат на время отъезда', act_welcome: 'с возвращением, бесплатная доставка',
    grp_price_ladder: 'лестница цен', grp_rival_dearer_reminder: 'только напоминание (у конкурента дороже)', grp_match: 'рядом, дали согласие',
    grp_near_branch: 'рядом другой филиал', grp_out_of_reach: 'вне зоны доставки', grp_other_city: 'в другом городе', grp_silent: 'молчат',
    grp_to_rival: 'заказывают у конкурента', grp_new_year: 'новогодний стол', grp_two_rhythms: 'большие и малые заказы', grp_big_elsewhere: 'большой заказ в другом месте',
    grp_left_early: 'уже уехали', grp_still_here: 'ещё здесь',
    cp_title: 'Кампании', cp_sub: 'Черновик → одобрена → измерена. В каждой кампании есть контрольная группа: результат измерен, а не угадан.',
    cp_new: 'Новая кампания', st_all: 'Все', st_draft: 'Черновик', st_approved: 'Одобрена', st_measured: 'Измерена',
    col_campaign: 'Кампания', col_scen: 'Сценарии', col_budget: 'Бюджет', col_offers: 'Предложения', col_control: 'Контроль', col_expected: 'Ожидаемая прибыль',
    col_result: 'Результат', col_status: 'Статус', res_wait_short: 'через 7 дней', cp_empty_h: 'Кампаний пока нет', cp_empty_p: 'Запланируйте первую со страницы «Сегодня» или кнопкой «Новая кампания».',
    cp_of: 'Кампания от {d}', back_campaigns: 'Кампании', approve: 'Одобрить (тест)', approving: 'Одобряю…', download: 'Список отправки (CSV)',
    approved_toast: 'Одобрено. Тестовый режим: ничего не отправлено.',
    dry_note: 'Тестовый режим: гостям ничего не отправлено. Список отправки готов: коды, время и тексты.', approved_at: 'одобрена: {d}',
    measured_note: 'Результат измерен против контрольной группы: эффект доказан в {p} из {n} сценариев.',
    k_treated: 'Получат предложение', k_treated_n: 'гостей, каждому своё', k_control: 'Контрольная группа', k_control_n: 'ничего не получают: {p} · для измерения',
    k_held: 'На паузе', k_held_n: 'студенты на каникулах, потом приветствие', k_expected: 'Ожидаемая прибыль', k_expected_n: 'диапазон {a} … {b}',
    k_spend: 'Расход на скидки', k_spend_n: 'из бюджета {b}',
    res_title: 'Результат против контрольной группы', res_sub: 'Через 7 дней после отправки · симулированные ответы', res_ordered: 'Доля заказавших',
    res_lift: 'Прирост', res_ci: '95% интервал: {a} … {b}', res_ci_est: '95% интервал (по всей группе): {a} … {b}', res_kept: 'Удержанные деньги', res_kept_n: 'за вычетом скидок',
    res_by: 'Прирост по сценариям, с 95% интервалом', no_effect: '0 = нет эффекта', res_wait_h: 'Результат через 7 дней',
    res_wait_p: '{c} гостей ничего не получат. Сравнив их с получившими предложение, мы точно измерим эффект.',
    by_title: 'По сценариям', col_sc: 'Сценарий', col_spend: 'Ожидаемый расход', col_gain: 'Ожидаемая прибыль', col_lift: 'Прирост', total: 'Итого', held_n: '{n} на паузе',
    offers_title: 'Предложения', offers_sub: 'Первые {n}. Полный список в CSV.', col_guest: 'Гость', col_offer: 'Предложение', col_code: 'Промокод', col_send: 'Отправка', col_message: 'Сообщение',
    rules_title: 'Правила', rule_send_window: 'Окно отправки', rule_consent: 'Согласие', rule_frequency_cap: 'Частота', rule_margin_floor: 'Порог маржи', rule_dry_run: 'Тестовый режим',
    yes: 'да', no: 'нет',
    nf_title: 'Новая кампания', nf_sub: 'Refill подберёт предложение каждому гостю и не выйдет за бюджет.', nf_budget: 'Бюджет', nf_budget_h: 'Максимум на скидки. Месячный лимит: {m}.',
    nf_sc: 'Какие сценарии', nf_sc_h: 'Если ничего не отмечено, берём все.', nf_maxd: 'Максимальная скидка', nf_rem: 'только напоминание',
    nf_submit: 'Запланировать кампанию', nf_wait: 'Составляю план: подбираю предложение каждому гостю…',
    nf_note: 'В каждом сценарии контрольная группа выделяется автоматически. Ничего не отправляется, пока вы не одобрите.',
    ch_title: 'Чат с агентом', ch_sub: 'Спрашивайте о гостях, сценариях и кампаниях простыми словами.', ch_new: 'Новый чат',
    ch_empty_h: 'Задайте вопрос агенту Refill', ch_empty_p: 'Агент читает ваши данные и отвечает с цифрами. Он ничего не отправляет и не меняет.',
    ch_placeholder: 'Напишите вопрос…', ch_send: 'Отправить', ch_working: 'Работаю…', ch_hint: 'Enter: отправить · Shift+Enter: новая строка',
    ch_s1: 'Почему гости замолчали?', ch_s2: 'В каком сценарии больше всего денег?', ch_s3: 'Что сделать с бюджетом 2 млн сум?', ch_s4: 'Какой результат у последней кампании?',
    set_title: 'Настройки', set_sub: 'Бюджет, ограничения и подключения.', g_limits: 'Бюджет и ограничения', g_limits_sub: 'Refill составляет каждый план в этих рамках.',
    f_budget: 'Бюджет в месяц', f_budget_h: 'Больше этой суммы на скидки за месяц не уйдёт.', f_maxd: 'Максимальная скидка', f_maxd_h: 'Ни одно предложение не даст скидку больше.',
    f_margin: 'Порог маржи', f_margin_h: 'Маржа блюда после скидки не опустится ниже.', f_freq: 'Интервал сообщений', f_freq_h: 'Одному гостю не больше одного сообщения в {n} дней.',
    days: 'дн.', f_window: 'Время отправки', f_window_h: 'По закону: только с 09:00 до 18:00. Изменить нельзя.', f_control: 'Контрольная группа',
    f_control_h: 'Столько гостей ничего не получают: так доказывается результат.', f_channels: 'Каналы', ch_telegram: 'Telegram-бот', ch_sms: 'SMS',
    ch_telegram_h: 'Через бот вашего ресторана', ch_sms_h: 'Только если нет бота', save: 'Сохранить', saving: 'Сохраняю…', saved: 'Сохранено',
    g_delever: 'Подключить Delever', signin_btn: 'Войти через Delever', signin_wait: 'Ждём одобрения Delever',
    signin_note: 'В один клик: вход обычным логином Delever и доступ только на чтение. Заработает после одобрения Delever.', delever_pilot: 'Пилот: мы сами подключим ваш ресторан к Delever. Пароль не нужен.',
    delever_on: 'Подключено', delever_sim: 'Сейчас показаны симулированные данные', f_rest: 'Ресторан', f_contact: 'Имя', f_phone: 'Телефон',
    send_request: 'Запросить подключение', request_sent: 'Заявка принята. Скоро свяжемся.', req_error: 'Укажите ресторан и телефон.',
    g_pay: 'Оплата', pay_click: 'Подписка через Click', soon: 'скоро', pay_note: 'Пока пилот бесплатный.',
    g_privacy: 'Конфиденциальность', privacy_text: 'Refill не хранит имена и телефоны гостей: только псевдонимные ID. Без вашего одобрения ничего не отправляется.',
    k_chance: 'шанс окупиться {p}', k_extra: 'Дополнительные заказы', k_extra_n: 'против контроля, диапазон {a} … {b}',
    fc_note: '{n} гостей пропущены: за последние 7 дней им уже ушло одобренное предложение.',
    sc_net: 'Во всей сети: {g} гостей · {m} в месяц', sc_other: 'Этот сценарий для {s} в сети: {g} гостей, {m} в месяц. Это не ваши гости.',
    tool_delever_scenarios: 'Проверяю семь сценариев', tool_delever_scenario_guests: 'Ищу гостей', tool_delever_switch_card: 'Сравниваю гостя здесь и в других местах', tool_delever_price_gap: 'Сравниваю цены', tool_delever_plan_offers: 'Планирую личные предложения в рамках бюджета', tool_delever_measure: 'Измеряю против контрольной группы', tool_delever_send_list: 'Готовлю список отправки', tool_delever_status: 'Читаю состояние данных', tool_delever_patterns: 'Ищу закономерности', tool_delever_segments: 'Группирую гостей', tool_delever_routines: 'Проверяю привычки гостей', tool_delever_guest_routines: 'Читаю привычки одного гостя', tool_delever_explain_guest: 'Объясняю одного гостя', tool_delever_quiet_windows: 'Ищу тихие часы', tool_delever_schema: 'Читаю структуру данных', tool_list_skills: 'Выбираю подход', tool_load_skill: 'Читаю подход', tool_guardrails: 'Проверяю правила',
    err_generic: 'Произошла ошибка',
  },
  en: {
    nav_today: 'Today', nav_scenarios: 'Scenarios', nav_campaigns: 'Campaigns', nav_chat: 'Chat with agent', nav_settings: 'Settings',
    badge_sim: 'Simulated', badge_dry: 'Dry run', menu: 'Menu', close: 'Close',
    sim_banner: 'Simulated network: invented restaurants, guests and numbers.',
    data_period: 'Data: {from} – {to}', agent_on: 'Agent online', agent_off: 'Agent: answers from data only',
    side_dry: 'Dry run: nothing is sent to guests.', loading: 'Loading…',
    err_title: 'Could not load the data', retry: 'Try again', no_data_h: 'No data yet', no_data_p: 'Once Delever is connected, your guests show up here.',
    som: 'so\'m', mln: 'mln', mlrd: 'bn', pp: 'pp', per_month: 'a month', guests: 'guests',
    hello_morning: 'Good morning', hello_day: 'Good afternoon', hello_evening: 'Good evening',
    today_sub: 'Who went quiet, why, and how to win them back: today\'s plan is here.', as_of: 'as of {d}',
    kpi_at_stake: 'Money at stake', kpi_at_stake_n: 'a month, from regulars who went quiet',
    kpi_guests: 'Guests to win back', kpi_guests_n: '{n} more away for the break: on hold',
    kpi_kept: 'Kept so far', kpi_kept_n: 'measured against a control group',
    kpi_campaigns: 'Campaigns approved', kpi_campaigns_n: 'dry run, nothing sent',
    actions_title: 'What to do now', actions_sub: 'The three reasons with the most money at stake. One click drafts the campaign.',
    plan_this: 'Plan this', planning: 'Planning…', budget_x: 'Budget: {v}', reachable_x: 'guests · {n} reachable',
    at_stake_m: 'a month at stake', offer: 'Offer', brief_title: 'Morning brief', brief_from: 'from the Refill agent', ask_agent: 'Ask the agent',
    lr_title: 'Latest measured result', lr_lift: 'more guests with the offer ordered than in the control group', lr_kept: 'kept',
    lr_proven: 'proven in {p} of {n} scenarios', lr_open: 'Open campaign', lr_none_h: 'No result yet',
    lr_none_p: 'Approve a campaign: 7 days later its result against the control group shows up here.', lr_draft: 'A draft is waiting for approval.',
    sc_title: 'Seven scenarios', sc_sub: 'Refill asks three questions about every quiet guest and plans a different offer for each, or sends nothing.',
    sc_total: '{g} guests in total, {m} a month. Part of each small group gets nothing: that is how the result is measured.',
    q_rival: 'Did they go to a rival?', q_life: 'Did their life change?', q_us: 'Did we change something?', n_scen: '{n} scenarios',
    legend_here: 'order here', legend_else: 'order elsewhere (not named)', legend_big: 'large dot = big order',
    lane_here: 'here', lane_else: 'elsewhere', row_recent: 'last 90 days', row_year: 'a year ago', tl_today: 'today',
    tl_aria: 'Orders of one example guest over time',
    ev_price: 'your price {a} → {b}', ev_stop: '{dish} on the stop list', ev_due: 'next big order due', band_break: 'school break', band_ny: 'New Year',
    sc_reach: 'guests · {n} reachable', sc_money: 'a month at stake', sc_money_away: 'a month when they are back', sc_money_new: 'a month they spend on plov',
    sc_hold: 'guests on hold', sc_new: 'new guests to invite', example_guest: 'Example guest', code: 'code', sends: 'sends {d}',
    msg_label: 'Telegram message', no_send: 'Nothing sent: no branch can deliver there.',
    result_7d: '7 days later', simulated_small: 'simulated', with_offer: 'with offer', control: 'control', proven: 'proven',
    not_proven: 'not proven yet (small group)', lift: 'Lift', kept: 'kept', res_after: 'Result after the simulated week.',
    held_text: '{n} guests on hold: nothing sent during the break. Only {p} ordered, so they really are away. Saved {v} of discounts. Welcome-backs go out on {d}.',
    held_short: '{n} guests on hold: nothing sent during the break; only {p} ordered; saved {v} of discounts.',
    for_owner: 'For the owner:', see_guests: 'Guest list', network_title: 'Network: 6 restaurants (all simulated)',
    nt_rest: 'Restaurant', nt_type: 'Type', nt_branches: 'Branches', nt_orders: 'Orders, 90 days', nt_guests: 'Guests', nt_price: 'Prices vs us',
    nt_home: 'Refill works here', nt_other: 'other cuisine', t_fast: 'fast food', t_plov: 'plov house',
    ex_12: 'Moved to another city: nothing sent, {m} a month written off honestly.',
    ex_2: 'For {s}: {e} nearby guests who agreed to partner offers · {b} left out (no consent) · {o} too far. Other restaurants are never named.',
    dr_sub: '{n} guests · top {k} by money', dr_privacy: 'Pseudonymous ids only. Refill stores no guest names or phones.',
    dr_empty: 'No guests in this scenario.', reach_telegram: 'Telegram', reach_app: 'app', reach_sms: 'SMS', reach_network: 'partner network', reach_none: 'no channel',
    sc_1: 'Price switch', sc_2: 'Taste match', sc_3: 'Quiet here, active elsewhere', sc_12: 'Moved, not left',
    sc_16: 'The dish that vanished', sc_14: 'The big table', sc_21: 'Away, not gone',
    why_1: 'Stopped here; orders the same dish at a rival for less.', why_2: 'Orders plov at two places, never at the third that delivers to them.',
    why_3: 'Overdue here by their own rhythm, still ordering elsewhere.', why_12: 'Moved home; another branch can reach the new address.',
    why_16: 'Their usual dish was on the stop list at their usual time.', why_14: 'Host a big order about once a month; the next one is due. New Year tables close on 29–30 Dec.',
    why_21: 'Students away for the winter break: hold, welcome them back later.',
    off_1: 'Their dish at the rival\'s price minus 1,000; a second step after 7 silent days.', off_2: 'A first-order code at the new restaurant (consent only).',
    off_3: 'Their usual dish, an hour before their usual time.', off_12: 'Free delivery from the nearest branch, no dish discount.',
    off_16: '"It\'s back" first; a code only as a second step.', off_14: '15,000 off a pre-order of 150,000+.', off_21: 'Nothing now; welcome back on 18 January.',
    ok_price: '{product} at {price} (then {price2}, then stop)', ok_price1: '{product} at {price}', ok_first: 'First order: {product} at {price}',
    ok_usual: '−{pct} on {product}', ok_delivery: 'Free delivery from {branch}', ok_back: '"It\'s back" message, no code',
    ok_preorder: '{gift} off a pre-order of {min}+', ok_hold: 'Hold until {until}, welcome back {back}', ok_reminder: 'A reminder, no discount',
    lad_now: 'now', lad_7d: 'if no order in 7 days', lad_still: 'if still no order', lad_friday: 'next Friday {t}',
    act_stop: 'stop: no further offers', act_back: 'it\'s back (no code)', act_stop_dearer: 'stop: they pay more there, a code is wasted',
    act_hold: 'hold: no spend while away', act_welcome: 'welcome back, free delivery',
    grp_price_ladder: 'price ladder', grp_rival_dearer_reminder: 'reminder only (rival costs more)', grp_match: 'nearby, gave consent',
    grp_near_branch: 'near another branch', grp_out_of_reach: 'out of reach', grp_other_city: 'in another city', grp_silent: 'silent',
    grp_to_rival: 'ordering at a rival', grp_new_year: 'New Year table', grp_two_rhythms: 'big + small orders', grp_big_elsewhere: 'big order elsewhere',
    grp_left_early: 'already away', grp_still_here: 'still here',
    cp_title: 'Campaigns', cp_sub: 'Draft → approved → measured. Every campaign keeps a control group: the result is measured, not guessed.',
    cp_new: 'New campaign', st_all: 'All', st_draft: 'Draft', st_approved: 'Approved', st_measured: 'Measured',
    col_campaign: 'Campaign', col_scen: 'Scenarios', col_budget: 'Budget', col_offers: 'Offers', col_control: 'Control', col_expected: 'Expected net',
    col_result: 'Result', col_status: 'Status', res_wait_short: 'in 7 days', cp_empty_h: 'No campaigns yet', cp_empty_p: 'Plan the first one from Today or with "New campaign".',
    cp_of: 'Campaign of {d}', back_campaigns: 'Campaigns', approve: 'Approve (dry run)', approving: 'Approving…', download: 'Download send list',
    approved_toast: 'Approved. Dry run: nothing was sent.',
    dry_note: 'Dry run: nothing was sent to guests. The send list is ready: codes, send times and texts.', approved_at: 'approved {d}',
    measured_note: 'Measured against the control group: the effect is proven in {p} of {n} scenarios.',
    k_treated: 'Get an offer', k_treated_n: 'guests, each their own offer', k_control: 'Control group', k_control_n: 'get nothing: {p} · to measure',
    k_held: 'On hold', k_held_n: 'students away, welcome back later', k_expected: 'Expected net', k_expected_n: 'range {a} … {b}',
    k_spend: 'Discount spend', k_spend_n: 'of {b} budget',
    res_title: 'Result against control', res_sub: '7 days after sending · simulated responses', res_ordered: 'Share who ordered',
    res_lift: 'Lift', res_ci: '95% interval: {a} … {b}', res_ci_est: '95% interval (pooled): {a} … {b}', res_kept: 'Money kept', res_kept_n: 'net of discounts',
    res_by: 'Lift by scenario, with 95% interval', no_effect: '0 = no effect', res_wait_h: 'Result in 7 days',
    res_wait_p: '{c} guests get nothing. Comparing them with the guests who got an offer measures the effect exactly.',
    by_title: 'By scenario', col_sc: 'Scenario', col_spend: 'Expected spend', col_gain: 'Expected gain', col_lift: 'Lift', total: 'Total', held_n: '{n} on hold',
    offers_title: 'Offers', offers_sub: 'The first {n}. The full list is in the CSV.', col_guest: 'Guest', col_offer: 'Offer', col_code: 'Code', col_send: 'Send', col_message: 'Message',
    rules_title: 'Rules', rule_send_window: 'Send window', rule_consent: 'Consent', rule_frequency_cap: 'Frequency', rule_margin_floor: 'Margin floor', rule_dry_run: 'Dry run',
    yes: 'yes', no: 'no',
    nf_title: 'New campaign', nf_sub: 'Refill picks an offer for each guest and stays inside the budget.', nf_budget: 'Budget', nf_budget_h: 'The most to spend on discounts. Monthly limit: {m}.',
    nf_sc: 'Which scenarios', nf_sc_h: 'Leave all unticked to include every scenario.', nf_maxd: 'Max discount', nf_rem: 'reminders only',
    nf_submit: 'Plan the campaign', nf_wait: 'Planning: picking an offer for each guest…',
    nf_note: 'Each scenario keeps its control group automatically. Nothing is sent until you approve.',
    ch_title: 'Chat with the agent', ch_sub: 'Ask about your guests, scenarios and campaigns in plain words.', ch_new: 'New chat',
    ch_empty_h: 'Ask the Refill agent', ch_empty_p: 'The agent reads your data and answers with numbers. It never sends or changes anything.',
    ch_placeholder: 'Type your question…', ch_send: 'Send', ch_working: 'Working…', ch_hint: 'Enter to send · Shift+Enter for a new line',
    ch_s1: 'Why did guests go quiet?', ch_s2: 'Which scenario has the most money at stake?', ch_s3: 'What should I do with a 2 mln so\'m budget?', ch_s4: 'How did the last campaign do?',
    set_title: 'Settings', set_sub: 'Budget, guardrails and connections.', g_limits: 'Budget and guardrails', g_limits_sub: 'Refill builds every plan inside these rules.',
    f_budget: 'Budget per month', f_budget_h: 'The most spent on discounts in a month.', f_maxd: 'Max discount', f_maxd_h: 'No offer gives a bigger discount.',
    f_margin: 'Margin floor', f_margin_h: 'A dish\'s margin never drops below this after the discount.', f_freq: 'Message limit', f_freq_h: 'At most one message per guest every {n} days.',
    days: 'days', f_window: 'Send window', f_window_h: 'The law: only 09:00 to 18:00. It cannot be changed.', f_control: 'Control group',
    f_control_h: 'This share of guests gets nothing: that is how the result is proven.', f_channels: 'Channels', ch_telegram: 'Telegram bot', ch_sms: 'SMS',
    ch_telegram_h: 'Through your restaurant\'s bot', ch_sms_h: 'Only when there is no bot', save: 'Save', saving: 'Saving…', saved: 'Saved',
    g_delever: 'Connect Delever', signin_btn: 'Sign in with Delever', signin_wait: 'Waiting for Delever\'s approval',
    signin_note: 'One click: log in with your usual Delever account and allow read-only access. It opens once Delever approves it.', delever_pilot: 'Pilot: we connect your restaurant with Delever for you. No password needed.',
    delever_on: 'Connected', delever_sim: 'Showing simulated data now', f_rest: 'Restaurant', f_contact: 'Name', f_phone: 'Phone',
    send_request: 'Ask to connect', request_sent: 'Request received. We will be in touch soon.', req_error: 'Enter the restaurant and a phone number.',
    g_pay: 'Payments', pay_click: 'Subscription via Click', soon: 'coming soon', pay_note: 'The pilot is free for now.',
    g_privacy: 'Privacy', privacy_text: 'Refill stores no guest names or phones: pseudonymous ids only. Nothing is sent without your approval.',
    k_chance: '{p} chance it pays off', k_extra: 'Extra orders', k_extra_n: 'vs control, range {a} … {b}',
    fc_note: '{n} guests skipped this time: an approved offer went to them in the last 7 days.',
    sc_net: 'Whole network: {g} guests · {m} a month', sc_other: 'This one is for {s} in the network: {g} guests, {m} a month. Not your guests.',
    tool_delever_scenarios: 'Checking the seven scenarios', tool_delever_scenario_guests: 'Finding the guests', tool_delever_switch_card: 'Comparing one guest here and elsewhere', tool_delever_price_gap: 'Comparing prices', tool_delever_plan_offers: 'Planning personal offers within the budget', tool_delever_measure: 'Measuring against control', tool_delever_send_list: 'Preparing the send list', tool_delever_status: 'Reading the data status', tool_delever_patterns: 'Looking for patterns', tool_delever_segments: 'Grouping guests', tool_delever_routines: 'Checking guests\' habits', tool_delever_guest_routines: 'Reading one guest\'s habits', tool_delever_explain_guest: 'Explaining one guest', tool_delever_quiet_windows: 'Finding quiet hours', tool_delever_schema: 'Reading the data structure', tool_list_skills: 'Choosing a playbook', tool_load_skill: 'Reading the playbook', tool_guardrails: 'Checking the rules',
    err_generic: 'Something went wrong',
  },
};
const MONTHS = {
  uz: ['yanvar', 'fevral', 'mart', 'aprel', 'may', 'iyun', 'iyul', 'avgust', 'sentabr', 'oktabr', 'noyabr', 'dekabr'],
  ru: ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря'],
  en: ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'],
};
const MSHORT = {
  uz: ['yan', 'fev', 'mar', 'apr', 'may', 'iyn', 'iyl', 'avg', 'sen', 'okt', 'noy', 'dek'],
  ru: ['янв', 'фев', 'мар', 'апр', 'мая', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'],
  en: ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'],
};
const WDAYS = {
  uz: ['yakshanba', 'dushanba', 'seshanba', 'chorshanba', 'payshanba', 'juma', 'shanba'],
  ru: ['воскресенье', 'понедельник', 'вторник', 'среда', 'четверг', 'пятница', 'суббота'],
  en: ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'],
};
// keep "15 000" / "1 000" on one line: thousands separators in the dictionary become no-break spaces
Object.values(I18N).forEach(d => Object.keys(d).forEach(k => { if (typeof d[k] === 'string') d[k] = d[k].replace(/(\d) (?=\d{3}(?!\d))/g, '$1\u00a0'); }));
const QUESTION = {'Did he go to a rival?': 'rival', 'Did his life change?': 'life', 'Did the restaurant change something?': 'us', 'Did we change something?': 'us'};
const GROUP_OF = {1: 'rival', 2: 'rival', 3: 'rival', 12: 'life', 14: 'life', 21: 'life', 16: 'us'};
const GOAL_ID = {price_switch: 1, taste_match: 2, network_gap: 3, moved: 12, dish_back: 16, big_table: 14, away: 21};

// ================================================================== state, i18n, formatting
const S = {lang: pickLang(), route: {name: 'today', args: []}, simulated: false, cpFilter: 'all',
  chat: {msgs: [], busy: false}, scData: null};
const FORCE_MOCK = new URLSearchParams(location.search).has('mock');
const $ = (s, r = document) => r.querySelector(s);
const NB = '\u00a0';

function pickLang() {
  const q = new URLSearchParams(location.search).get('lang');
  const v = q || localStorage.getItem('refill.lang') || 'uz';
  return I18N[v] ? v : 'uz';
}
/** plain text (for text nodes, attributes built with esc, SVG labels) */
function tp(key, vars) {
  let s = I18N[S.lang][key] ?? I18N.en[key] ?? key;
  if (vars) s = s.replace(/\{(\w+)\}/g, (m, k) => (vars[k] ?? m));
  return s;
}
/** HTML-safe: the dictionary is trusted, values are escaped */
function t(key, vars) {
  if (!vars) return esc(tp(key));
  const ev = {};
  Object.keys(vars).forEach(k => { ev[k] = esc(vars[k]); });
  return esc(I18N[S.lang][key] ?? I18N.en[key] ?? key).replace(/\{(\w+)\}/g, (m, k) => (ev[k] ?? m));
}
function num(v, dec = 0) {
  if (v == null || v === '' || isNaN(v)) return '—';
  const n = Number(v), s = Math.abs(n).toFixed(dec);
  let [i, f] = s.split('.');
  i = i.replace(/\B(?=(\d{3})+(?!\d))/g, NB);
  return (n < 0 && Number(s) !== 0 ? '−' : '') + i + (f ? (S.lang === 'en' ? '.' : ',') + f : '');
}
function moneyParts(v) {
  if (v == null || isNaN(v)) return {n: '—', u: ''};
  const a = Math.abs(v);
  if (a >= 1e9) return {n: num(v / 1e9, 2), u: `${tp('mlrd')} ${tp('som')}`};
  if (a >= 1e8) return {n: num(v / 1e6), u: `${tp('mln')} ${tp('som')}`};
  if (a >= 1e6) return {n: num(v / 1e6, Math.round(a / 1e5) % 10 === 0 ? 0 : 1), u: `${tp('mln')} ${tp('som')}`};
  return {n: num(v), u: tp('som')};
}
const money = v => { const p = moneyParts(v); return p.u ? p.n + NB + p.u : p.n; };
const moneyHtml = v => { const p = moneyParts(v); return `${esc(p.n)}${p.u ? `<small>${esc(p.u)}</small>` : ''}`; };
const pct = v => (v == null || isNaN(v) ? '—' : (v > 0 && v < 0.1 ? num(v * 100, 1) : num(v * 100)) + '%');
const pp = v => (v == null || isNaN(v) ? '—' : (v > 0 ? '+' : '') + num(v, 1) + NB + tp('pp'));
const ppTick = v => (v > 0 ? '+' : '') + num(v, v % 1 ? 1 : 0);
const F = {num, pct, pp, ppTick};
function parseD(s) {
  if (s instanceof Date) return s;
  if (!s) return null;
  const str = String(s).trim().replace(' ', 'T');
  const d = new Date(str.length === 10 ? str + 'T00:00:00' : str);
  return isNaN(d) ? null : d;
}
function dateShort(d) {
  d = parseD(d);
  if (!d) return '—';
  return S.lang === 'uz' ? `${d.getDate()}-${MSHORT.uz[d.getMonth()]}` : `${d.getDate()} ${MSHORT[S.lang][d.getMonth()]}`;
}
function dateLong(d) {
  d = parseD(d);
  if (!d) return '—';
  return S.lang === 'uz' ? `${d.getDate()}-${MONTHS.uz[d.getMonth()]}` : `${d.getDate()} ${MONTHS[S.lang][d.getMonth()]}`;
}
const hhmm = d => { d = parseD(d); return d ? `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}` : ''; };
const dateTime = s => { const d = parseD(s); if (!d) return String(s || '—'); return `${dateShort(d)}, ${hhmm(d)}`; };
const plainName = s => String(s || '').replace(/\s*\(simulated\)\s*/i, '').trim();
const scId = c => Number(c.id ?? c.scenario ?? GOAL_ID[c.goal]);
const scTitle = c => {
  const id = scId(c), k = 'sc_' + id, api = (((S.i18n || {}).title || {})[S.lang] || {})[id];
  return api || (I18N[S.lang][k] ? tp(k) : (c.title || `#${id}`));
};

// ================================================================== icons (inline, no assets)
const I = (p, w = 1.8) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${p}</svg>`;
const ICON = {
  today: I('<path d="M4 11.5 12 5l8 6.5"/><path d="M6 10v9h12v-9"/><path d="M10 19v-5h4v5"/>'),
  scenarios: I('<circle cx="12" cy="12" r="8"/><path d="M12 8v4l2.5 2.5"/>'),
  campaigns: I('<path d="M4 10v4a1 1 0 0 0 1 1h2l5 4V5L7 9H5a1 1 0 0 0-1 1z"/><path d="M16 9a4 4 0 0 1 0 6"/><path d="M18.5 6.5a7.5 7.5 0 0 1 0 11"/>'),
  chat: I('<path d="M5 18.5V6a1.5 1.5 0 0 1 1.5-1.5h11A1.5 1.5 0 0 1 19 6v8a1.5 1.5 0 0 1-1.5 1.5H8.5z"/><path d="M9 9.5h6M9 12h4"/>'),
  settings: I('<path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>'),
  arrowR: I('<path d="M5 12h14M13 6l6 6-6 6"/>'),
  back: I('<path d="M19 12H5M11 18l-6-6 6-6"/>'),
  download: I('<path d="M12 4v11M7 10l5 5 5-5"/><path d="M5 19h14"/>'),
  check: I('<path d="M5 12.5l4.5 4.5L19 7.5"/>', 2.2),
  x: I('<path d="M6 6l12 12M18 6 6 18"/>'),
  lock: I('<rect x="5" y="10.5" width="14" height="9.5" rx="2"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/>'),
  info: I('<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5M12 8h.01"/>'),
  clock: I('<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>'),
  flask: I('<path d="M9.5 4h5M10.5 4v5L5.5 18a1.5 1.5 0 0 0 1.3 2h10.4a1.5 1.5 0 0 0 1.3-2l-5-9V4"/><path d="M8 14h8"/>'),
  send: I('<path d="M5 12h13M13 6l6 6-6 6"/>', 2.2),
  plus: I('<path d="M12 5v14M5 12h14"/>', 2),
  spark: I('<path d="M12 4v4M12 16v4M4 12h4M16 12h4M6.5 6.5l2.5 2.5M15 15l2.5 2.5M6.5 17.5 9 15M15 9l2.5-2.5"/>'),
  shield: I('<path d="M12 3.5 5 6v5.5c0 4.4 3 7.6 7 9 4-1.4 7-4.6 7-9V6z"/><path d="M9 12l2 2 4-4"/>'),
  msg: I('<path d="M20 4 3 11l6 2 2 6 9-15z"/>'),
  mark: `<svg viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17.2 7.6A7 7 0 1 0 19 13"/><path d="M14.6 4.6l3 3-3.4 2.4"/></svg>`,
};

// ================================================================== data: real endpoint first, mock as fallback
const FALLBACK = new Set([404, 405, 501, 502, 503, 504]);
function note(r) { if (r && r.simulated) { S.simulated = true; renderBanner(); } return r; }
async function api(path, {method = 'GET', body} = {}) {
  if (!FORCE_MOCK) {
    try {
      const r = await fetch('/api/app/' + path, {method, headers: body ? {'Content-Type': 'application/json'} : {}, body: body ? JSON.stringify(body) : undefined});
      const json = (r.headers.get('content-type') || '').includes('json');
      if (r.ok && json) return note(await r.json());
      if (json && !FALLBACK.has(r.status)) {
        let j = null;
        try { j = await r.json(); } catch (e) { /* broken json */ }
        return {error: (j && (j.error || j.detail)) || `HTTP ${r.status}`};
      }
    } catch (e) { /* server not reachable: use the mock */ }
  }
  console.info(`[refill] mock data: ${method} /api/app/${path}`);
  return note(await mock.handle(path, method, body)) || {error: 'no data'};
}
const cache = {};
function cached(key, fn, force) {
  if (force || !cache[key]) {
    cache[key] = fn().then(r => { if (!r || r.error) delete cache[key]; return r; }, e => { delete cache[key]; throw e; });
  }
  return cache[key];
}
const getMe = f => cached('me', () => api('me'), f);
const getScenarios = f => cached('scenarios', () => api('scenarios').then(r => { if (r && r.i18n) S.i18n = r.i18n; return r; }), f);
const getSettings = f => cached('settings', () => api('settings'), f);
const invalidate = (...keys) => keys.forEach(k => delete cache[k]);

async function chatStream(body, onEvent) {
  let r = null;
  if (!FORCE_MOCK) {
    try {
      r = await fetch('/api/app/chat', {method: 'POST', headers: {'Content-Type': 'application/json', Accept: 'text/event-stream'}, body: JSON.stringify(body)});
    } catch (e) { r = null; }
  }
  const ct = r ? r.headers.get('content-type') || '' : '';
  if (r && r.ok && ct.includes('event-stream') && r.body) {
    const reader = r.body.getReader(), dec = new TextDecoder();
    let buf = '';
    const flush = chunk => {
      const data = chunk.split('\n').filter(l => l.startsWith('data:')).map(l => l.slice(5).replace(/^ /, '')).join('\n');
      if (!data) return;
      try { onEvent(JSON.parse(data)); } catch (e) { /* skip a broken line */ }
    };
    for (;;) {
      const {value, done} = await reader.read();
      if (done) break;
      buf = (buf + dec.decode(value, {stream: true})).replace(/\r\n/g, '\n');
      let i;
      while ((i = buf.indexOf('\n\n')) >= 0) { flush(buf.slice(0, i)); buf = buf.slice(i + 2); }
    }
    if (buf.trim()) flush(buf);
    return;
  }
  if (r && r.ok && ct.includes('json')) {
    try {
      const j = await r.json();
      onEvent(j.error ? {type: 'error', text: j.error} : {type: 'answer', text: j.text || j.answer || ''});
    } catch (e) { onEvent({type: 'error', text: tp('err_generic')}); }
    return;
  }
  if (r && !r.ok && ct.includes('json') && !FALLBACK.has(r.status)) { onEvent({type: 'error', text: `HTTP ${r.status}`}); return; }
  console.info('[refill] mock data: POST /api/app/chat');
  for await (const ev of mock.chatStream(body.message, {lang: S.lang, title: scTitle, money, num})) onEvent(ev);
}

// ================================================================== shell
const NAV = [['today', 'nav_today'], ['scenarios', 'nav_scenarios'], ['campaigns', 'nav_campaigns'], ['chat', 'nav_chat'], ['settings', 'nav_settings']];
function renderNav() {
  $('#nav').innerHTML = NAV.map(([id, k]) => `<a href="#/${id}" data-nav="${id}" class="${S.route.name === id ? 'on' : ''}"${S.route.name === id ? ' aria-current="page"' : ''}>${ICON[id]}<span>${t(k)}</span></a>`).join('');
  document.querySelectorAll('#langs button').forEach(b => { b.classList.toggle('on', b.dataset.lang === S.lang); b.setAttribute('aria-pressed', b.dataset.lang === S.lang); });
  $('#menuBtn').setAttribute('aria-label', tp('menu'));
}
async function renderTop() {
  const me = await getMe();
  if (!me || me.error) return;
  if (me.simulated) S.simulated = true;
  $('#rest').textContent = plainName(me.restaurant) || 'Refill';
  $('#badges').innerHTML = (me.simulated ? `<span class="badge sim">${ICON.flask}${t('badge_sim')}</span>` : '') +
    (me.dry_run ? `<span class="badge dry">${t('badge_dry')}</span>` : '');
  $('#period').textContent = me.period ? tp('data_period', {from: dateShort(me.period.from), to: dateShort(me.period.to)}) : '';
  const ai = $('#aistatus');
  ai.hidden = false;
  ai.classList.toggle('off', !me.ai_ready);
  ai.querySelector('span').textContent = tp(me.ai_ready ? 'agent_on' : 'agent_off');
  ai.title = tp(me.ai_ready ? 'agent_on' : 'agent_off');
  $('#sidenote').textContent = me.dry_run ? tp('side_dry') : '';
  renderBanner();
}
function renderBanner() {
  const b = $('#simbanner');
  b.hidden = !S.simulated;
  if (S.simulated) b.innerHTML = `${ICON.flask}<span>${t('sim_banner')}</span>`;
}
function setLang(l) {
  if (!I18N[l] || l === S.lang) return;
  S.lang = l;
  localStorage.setItem('refill.lang', l);
  document.documentElement.lang = l;
  invalidate('today');
  renderNav();
  renderTop();
  route(true);
}
const app = () => $('#app');
function openNav() { app().classList.add('nav-open'); $('#menuBtn').setAttribute('aria-expanded', 'true'); }
function closeNav() { app().classList.remove('nav-open'); $('#menuBtn').setAttribute('aria-expanded', 'false'); }

// tooltip (charts): any element with data-tip
const tipEl = () => $('#tip');
function showTip(el) {
  const tip = tipEl(), a = el.querySelector('.fr-dot, .ci-dot, circle') || el, r = a.getBoundingClientRect();
  tip.textContent = el.dataset.tip;
  tip.classList.add('on');
  const w = tip.offsetWidth, x = Math.min(window.innerWidth - w / 2 - 8, Math.max(w / 2 + 8, r.left + r.width / 2));
  tip.style.left = x + 'px';
  tip.style.top = Math.max(tip.offsetHeight + 16, r.top) + 'px';
}
function hideTip() { tipEl().classList.remove('on'); }

let toastTimer = null;
function toast(msg, ok = true) {
  const el = $('#toast');
  el.innerHTML = `${ok ? ICON.check : ICON.info}<span>${esc(msg)}</span>`;
  el.classList.add('on');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('on'), 3200);
}

// drawer (side panel)
let drawerClose = null, drawerSeq = 0;
function openDrawer(html, onClose) {
  const d = $('#drawer'), s = $('#drawerScrim');
  d._seq = ++drawerSeq;
  d.innerHTML = html;
  d.hidden = false;
  s.hidden = false;
  drawerClose = onClose || null;
  requestAnimationFrame(() => { d.classList.add('on'); s.classList.add('on'); const c = d.querySelector('.d-close'); if (c) c.focus(); });
  document.body.style.overflow = 'hidden';
}
function closeDrawer() {
  const d = $('#drawer'), s = $('#drawerScrim');
  if (d.hidden) return;
  d.classList.remove('on');
  s.classList.remove('on');
  document.body.style.overflow = '';
  setTimeout(() => { if (!d.classList.contains('on')) { d.hidden = true; s.hidden = true; d.innerHTML = ''; } }, 230);
  const cb = drawerClose;
  drawerClose = null;
  if (cb) cb();
}
const drawerHead = (title, sub) => `<div class="d-head"><div><h2 id="drawerTitle">${title}</h2>${sub ? `<div class="sub">${sub}</div>` : ''}</div>
  <button type="button" class="d-close" data-close aria-label="${t('close')}">${ICON.x}</button></div>`;

// ================================================================== router
const ROUTES = {today: pageToday, scenarios: pageScenarios, campaigns: pageCampaigns, chat: pageChat, settings: pageSettings};
let seq = 0;
function parseHash() {
  const h = location.hash.replace(/^#\/?/, '');
  const [name, ...rest] = h.split('/').filter(Boolean);
  return {name: ROUTES[name] ? name : 'today', args: rest.map(decodeURIComponent)};
}
async function route(keepScroll) {
  const r = parseHash(), same = r.name === S.route.name;
  closeNav();
  hideTip();
  if (!$('#drawer').hidden) { drawerClose = null; closeDrawer(); }
  S.route = r;
  renderNav();
  document.title = `${tp('nav_' + r.name)} · Refill`;
  const my = ++seq, alive = () => my === seq;
  const v = $('#view');
  if (!(keepScroll === true) && !same) window.scrollTo(0, 0);
  try {
    await ROUTES[r.name](v, r.args, alive);
  } catch (e) {
    console.error(e);
    if (alive()) v.innerHTML = errBox(e.message || tp('err_generic'));
  }
}
function errBox(msg) {
  return `<div class="err-box"><div><b>${t('err_title')}</b><div class="small">${esc(msg)}</div></div><button class="btn sm" type="button" data-retry>${t('retry')}</button></div>`;
}
function emptyBox(icon, h, p, extra = '') {
  return `<div class="card empty"><div class="ic">${icon}</div><h3>${h}</h3><p>${p}</p>${extra}</div>`;
}
const skelPage = (tiles = true) => `<div class="skel" style="height:30px;width:240px;margin-bottom:10px"></div><div class="skel" style="height:16px;width:420px;max-width:80%;margin-bottom:24px"></div>
  ${tiles ? '<div class="skel-tiles"><div class="skel"></div><div class="skel"></div><div class="skel"></div><div class="skel"></div></div>' : ''}
  <div class="skel" style="height:220px;margin-top:18px;border-radius:16px"></div>`;

// ================================================================== offers, text helpers
function offerText(o, fallback) {
  if (!o || typeof o !== 'object') return fallback || '';
  const price = v => (v ? money(v) : '');
  const steps = o.ladder || [];
  switch (o.kind) {
    case 'price_ladder': {
      const p2 = (steps.find(s => s.step === 2) || {}).price;
      return p2 ? tp('ok_price', {product: o.product, price: price(o.offer_price), price2: price(p2)}) : tp('ok_price1', {product: o.product, price: price(o.offer_price)});
    }
    case 'first_order': return tp('ok_first', {product: o.product, price: price(o.offer_price)});
    case 'usual_dish': return tp('ok_usual', {product: o.product, pct: Math.round((o.level || 0) * 100) + '%'});
    case 'free_delivery': return tp('ok_delivery', {branch: o.branch || ''});
    case 'its_back': return tp('ok_back');
    case 'pre_order': case 'big_order': return tp('ok_preorder', {gift: price(o.gift_uzs), min: price(o.min_order)});
    case 'hold': return tp('ok_hold', {until: dateLong(o.hold_until), back: dateLong(o.welcome_back)});
    case 'reminder': return tp('ok_reminder');
    default: return fallback || o.note || o.kind || '';
  }
}
function ladderWhen(s) {
  const w = String(s || '');
  if (w === 'now') return tp('lad_now');
  if (/^if no order in 7 days/.test(w)) return tp('lad_7d');
  if (/^if still no order/.test(w)) return tp('lad_still');
  let m = w.match(/^next Friday (\d\d:\d\d)$/);
  if (m) return tp('lad_friday', {t: m[1]});
  m = w.match(/^(\d{4}-\d\d-\d\d) \.\. (\d{4}-\d\d-\d\d)$/);
  if (m) return `${dateShort(m[1])} – ${dateShort(m[2])}`;
  if (/^\d{4}-\d\d-\d\d( \d\d:\d\d)?$/.test(w)) return w.length > 10 ? `${dateShort(w)}, ${hhmm(w)}` : dateShort(w);
  return w;
}
function ladderAction(a) {
  const s = String(a || '');
  if (/^stop: no further/.test(s)) return tp('act_stop');
  if (/^it's back/.test(s)) return tp('act_back');
  if (/^stop: they pay more/.test(s)) return tp('act_stop_dearer');
  if (/^hold/.test(s)) return tp('act_hold');
  if (/^welcome back/.test(s)) return tp('act_welcome');
  return s;
}
const reachLabel = r => tp('reach_' + (r && I18N.en['reach_' + r] ? r : 'none'));
const msgText = o => (S.lang === 'ru' ? o.text_ru || o.text_uz : o.text_uz || o.text_ru) || '';
const msgLang = o => (S.lang === 'ru' && o.text_ru ? 'ru' : 'uz');
function csvDownload(name, rows) {
  const q = v => `"${String(v ?? '').replace(/"/g, '""')}"`;
  const blob = new Blob(['\ufeff' + rows.map(r => r.map(q).join(',')).join('\n')], {type: 'text/csv;charset=utf-8'});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500);
}
function busyBtn(btn, label) {
  btn.disabled = true;
  btn.dataset.label = btn.innerHTML;
  btn.innerHTML = `<span class="spin"></span>${esc(label)}`;
}
function freeBtn(btn) { btn.disabled = false; if (btn.dataset.label) btn.innerHTML = btn.dataset.label; }

// ================================================================== page: today
function greeting() { const h = new Date().getHours(); return tp(h < 12 ? 'hello_morning' : h < 18 ? 'hello_day' : 'hello_evening'); }
async function pageToday(v, args, alive) {
  v.innerHTML = skelPage();
  const [me, td, cps] = await Promise.all([getMe(), cached('today', () => api('today?lang=' + S.lang)), api('campaigns')]);
  if (!alive()) return;
  if (!td || td.error) {
    v.innerHTML = td && /no data/i.test(td.error || '') ? emptyBox(ICON.info, t('no_data_h'), t('no_data_p')) : errBox(td ? td.error : '');
    return;
  }
  const now = new Date();
  const asof = td.as_of || (me && me.as_of);
  const kp = Object.fromEntries((td.kpis || []).map(k => [k.id, k]));
  const tile = (id, label, value, noteHtml, hero) => `<div class="tile${hero ? ' hero' : ''}"><div class="label">${label}</div><div class="value">${value}</div>${noteHtml ? `<div class="note">${noteHtml}</div>` : ''}</div>`;
  const tiles = [
    kp.at_stake && tile('at_stake', t('kpi_at_stake'), moneyHtml(kp.at_stake.value), t('kpi_at_stake_n'), true),
    kp.guests && tile('guests', t('kpi_guests'), esc(num(kp.guests.value)), td.on_hold ? t('kpi_guests_n', {n: num(td.on_hold)}) : ''),
    kp.kept && tile('kept', t('kpi_kept'), moneyHtml(kp.kept.value), t('kpi_kept_n')),
    kp.campaigns && tile('campaigns', t('kpi_campaigns'), esc(num(kp.campaigns.value)), t('kpi_campaigns_n')),
  ].filter(Boolean).join('');
  const acts = (td.actions || []).slice(0, 3).map(a => {
    const id = Number(a.scenario);
    const why = a.why ? esc(a.why) : I18N[S.lang]['why_' + id] ? t('why_' + id) : '';
    const off = a.offer ? esc(a.offer) : I18N[S.lang]['off_' + id] ? t('off_' + id) : '';
    const budget = a.suggested_budget_uzs || 2000000;
    return `<article class="act">
      <div class="top-row"><span class="num-badge">${id}</span><h3>${esc(a.title || scTitle({id}))}</h3></div>
      <div class="why">${why}</div>
      <div class="nums"><div><b>${esc(num(a.guests))}</b><span>${a.reachable != null ? t('reachable_x', {n: num(a.reachable)}) : t('guests')}</span></div>
        <div><b>${moneyHtml(a.money_30d)}</b><span>${t('at_stake_m')}</span></div></div>
      <div class="offer-line"><b>${t('offer')}:</b> ${off}</div>
      <div class="foot"><button class="btn primary" type="button" data-plan="${id}" data-budget="${budget}">${ICON.plus}${t('plan_this')}</button>
        <span class="faint small">${t('budget_x', {v: money(budget)})}</span></div></article>`;
  }).join('');
  const list = (cps && cps.campaigns) || [];
  const measured = list.find(c => c.status === 'measured' && c.result && c.result.lift_pp != null);
  const draft = list.find(c => c.status === 'draft');
  const lr = measured ? `<div class="card mini-res"><h3>${t('lr_title')}</h3><div class="card-sub">${esc(dateLong(measured.created_at))}</div>
      <div style="display:flex;gap:26px;flex-wrap:wrap;margin:16px 0 6px">
        <div><div class="big">${esc(pp(measured.result.lift_pp))}</div><div class="faint small" style="max-width:200px">${t('lr_lift')}</div></div>
        ${measured.result.kept_uzs != null ? `<div><div class="big">${esc(money(measured.result.kept_uzs))}</div><div class="faint small">${t('lr_kept')}</div></div>` : ''}</div>
      ${measured.result.proven != null && measured.result.scenarios_measured ? `<div style="margin:10px 0 14px"><span class="proven">✓ ${t('lr_proven', {p: measured.result.proven, n: measured.result.scenarios_measured})}</span></div>` : ''}
      <a class="btn sm" href="#/campaigns/${encodeURIComponent(measured.plan_id)}">${t('lr_open')}${ICON.arrowR}</a></div>`
    : `<div class="card"><h3>${t('lr_none_h')}</h3><p class="muted small" style="margin:6px 0 12px">${t('lr_none_p')}</p>
      ${draft ? `<a class="btn sm" href="#/campaigns/${encodeURIComponent(draft.plan_id)}">${t('lr_draft')}${ICON.arrowR}</a>` : ''}</div>`;
  v.innerHTML = `
    <div class="hello"><div><h1>${esc(greeting())}</h1>
      <div class="sub">${esc(dateLong(now))}, ${esc(WDAYS[S.lang][now.getDay()])} · ${t('today_sub')}</div></div>
      ${asof ? `<span class="chip">${ICON.clock.replace('<svg', '<svg style="width:14px;height:14px"')}${t('as_of', {d: `${dateShort(asof)}, ${hhmm(asof)}`})}</span>` : ''}</div>
    <div class="tiles lead">${tiles}</div>
    ${acts ? `<div class="section"><div class="sh-row"><div><h2 class="sh">${t('actions_title')}</h2><div class="sub">${t('actions_sub')}</div></div></div><div class="acts-wrap"><div class="acts">${acts}</div></div></div>` : ''}
    <div class="section two">
      <div class="card"><div class="brief-head"><span class="avatar">${ICON.mark}</span><div><h3>${t('brief_title')}</h3><div class="card-sub">${t('brief_from')}</div></div></div>
        <div class="brief md">${md(String(td.brief || '').replace(/\s*\(simulated\)/gi, ''))}</div>
        <a class="btn sm" href="#/chat" style="margin-top:6px">${ICON.chat}${t('ask_agent')}</a></div>
      ${lr}
    </div>`;
}
async function planScenario(btn) {
  const id = Number(btn.dataset.plan), budget = Number(btn.dataset.budget) || 2000000;
  busyBtn(btn, tp('planning'));
  const r = await api('campaigns/plan', {method: 'POST', body: {budget_uzs: budget, scenarios: [id]}});
  if (!r || r.error || !r.plan_id) { freeBtn(btn); toast((r && r.error) || tp('err_generic'), false); return; }
  invalidate('today');
  location.hash = '#/campaigns/' + encodeURIComponent(r.plan_id);
}

// ================================================================== page: scenarios
function rowsFor(c, ex, asof) {
  const today = d0(asof), from = addDays(today, -90), f = ex.facts || {};
  const recent = ex.timeline.filter(p => p.period === 'recent'), ya = ex.timeline.filter(p => p.period === 'year_ago');
  const id = scId(c), ev = [];
  if (id === 1 && f.price_changed) ev.push({t: d0(f.price_changed), label: tp('ev_price', {a: num(f.home_price_before), b: num(f.home_price)})});
  if (id === 16) (f.dates_iso || []).forEach((d, i) => ev.push({t: d0(d), label: i === 0 ? tp('ev_stop', {dish: f.dish || ''}) : ''}));
  if (id === 14 && f.next_due) ev.push({t: d0(f.next_due), label: tp('ev_due')});
  const rows = [{label: tp('row_recent'), from, to: addDays(today, 1), endLabel: tp('tl_today'), dots: recent, events: ev}];
  if (ya.length) {
    const bands = [];
    if (id === 21 && f.paused_last_year) { const [a, b] = f.paused_last_year.split(' .. '); bands.push({from: d0(a), to: d0(b), label: tp('band_break')}); }
    if (id === 14) bands.push({from: new Date(today.getFullYear() - 1, 11, 28), to: new Date(today.getFullYear(), 0, 1), label: tp('band_ny')});
    rows.push({label: tp('row_year'), from: addDays(today, -391), to: addDays(today, -323), dots: ya, bands});
  }
  return rows;
}
const tipOf = p => `${dateShort(new Date(p.t))} · ${p.where === 'here' ? tp('lane_here') : tp('lane_else')}${p.dish ? ' · ' + p.dish : ''} · ${money(p.uzs)}`;
function fillTimelines(root) {
  const data = S.scData;
  if (!data) return;
  root.querySelectorAll('.tl[data-tl]').forEach(el => {
    const c = data.scenarios.find(x => String(scId(x)) === el.dataset.tl);
    if (!c || !c.example || !c.example.timeline) return;
    el.innerHTML = timeline(rowsFor(c, c.example, data.as_of), {W: el.clientWidth || 440, lanes: {here: tp('lane_here'), elsewhere: tp('lane_else')}, tipOf, dateShort, aria: tp('tl_aria')});
  });
}
function scResult(c) {
  const r = c.result;
  if (!r) return `<div class="res"><div class="res-h faint">${t('res_after')}</div></div>`;
  const head = `<div class="res-h"><b>${t('result_7d')}</b><span class="chip">${t('simulated_small')}</span>`;
  if (r.held != null) {
    return `<div class="res">${head}</div><div class="extra">${t('held_text', {n: num(r.held), p: pct(r.ordered_while_held), v: money(r.spend_avoided_uzs), d: dateLong(c.welcome_back)})}</div></div>`;
  }
  const ci = r.lift_ci95_pp || r.ci || [];
  return `<div class="res">${head}${r.proven ? `<span class="proven">✓ ${t('proven')}</span>` : `<span class="notproven">${t('not_proven')}</span>`}</div>
    ${resultBars(r, {withOffer: tp('with_offer'), control: tp('control')}, F)}
    <div class="res-line"><span>${t('lift')}</span><strong>${esc(pp(r.lift_pp))}</strong>${ci.length ? `<span>95%: ${esc(pp(ci[0]))} … ${esc(pp(ci[1]))}</span>` : ''}
      ${r.net_kept_uzs != null ? `<span>· ${t('kept')} <strong>${esc(money(r.net_kept_uzs))}</strong></span>` : ''}</div>
    ${ci.length ? ciRange(r.lift_pp, ci[0], ci[1], {lift: tp('lift')}, F) : ''}</div>`;
}
function scExtra(c) {
  const id = scId(c);
  if (id === 16 && c.branch_losses && c.branch_losses.length) return `<div class="extra"><b>${t('for_owner')}</b> ${esc(c.branch_losses[0].text)}.</div>`;
  if (id === 12 && c.money_lost_30d != null && (c.groups || {}).other_city) return `<div class="extra">${t('ex_12', {m: money(c.money_lost_30d - c.money_30d)})}</div>`;
  if (id === 2 && c.eligible != null) return `<div class="extra">${t('ex_2', {s: plainName(c.sender), e: num(c.eligible), b: num(c.blocked_no_consent), o: num(c.outside_area)})}</div>`;
  return '';
}
/** this restaurant's own guests and money on a card ("home"); away guests keep the card's money (spend avoided) */
function mineOf(c) {
  const h = c.home;
  if (!h) return {guests: c.guests, reachable: c.reachable, money_30d: c.money_30d};
  return {guests: h.guests, reachable: h.reachable, money_30d: c.goal === 'away' ? c.money_30d : h.money_30d};
}
const isOther = c => !!(c.home && !c.home.guests && c.guests);
function scCard(c) {
  const id = scId(c), ex = c.example || {}, o = ex.offer || {};
  const blk = (v, l) => `<div><b>${esc(v)}</b><span>${l}</span></div>`;
  const m = mineOf(c);
  const hl = isOther(c) ? `<div class="hl-other">${t('sc_other', {s: plainName(c.sender) || '—', g: num(c.guests), m: money(c.money_30d)})}</div>`
    : `<div class="hl">${id === 21 ? blk(num(m.guests), t('sc_hold')) + blk(money(m.money_30d), t('sc_money_away'))
      : id === 2 ? blk(num(m.guests), t('sc_new')) + blk(money(m.money_30d), t('sc_money_new'))
        : blk(num(m.guests), t('sc_reach', {n: num(m.reachable)})) + blk(money(m.money_30d), t('sc_money'))}</div>` +
      (c.home && c.home.guests !== c.guests ? `<div class="hl-net">${t('sc_net', {g: num(c.guests), m: money(c.money_30d)})}</div>` : '');
  const steps = (o.ladder || []).map(s => `<span class="step">${s.step}. ${esc(ladderWhen(s.when))}: ${s.price ? esc(money(s.price)) : esc(ladderAction(s.action))}</span>`).join('');
  const groups = Object.entries(c.groups || {}).filter(([k]) => I18N.en['grp_' + k]).map(([k, n]) => `<span class="chip"><b>${esc(num(n))}</b> ${t('grp_' + k)}</span>`).join('');
  const txt = msgText(ex);
  return `<article class="sc" data-sc="${id}" tabindex="0" role="button" aria-label="${esc(scTitle(c))}: ${t('see_guests')}">
    <div class="head"><span class="num-badge">${id}</span><h3>${esc(scTitle(c))}</h3><span class="open" title="${t('see_guests')}">${ICON.arrowR}</span></div>
    ${hl}
    ${ex.timeline ? `<div class="tl" data-tl="${id}"></div>` : ''}
    ${ex.reason ? `<div class="reason"><span class="lbl">${t('example_guest')}</span>${esc(ex.reason)}</div>` : ''}
    <div class="offerbox"><div class="o-top"><span><b>${t('offer')}:</b> ${esc(offerText(o, ex.offer_label))}</span>
        ${ex.code ? `<span class="faint">${t('code')} <code>${esc(ex.code)}</code></span>` : ''}${ex.send_at ? `<span class="faint">${t('sends', {d: dateTime(ex.send_at)})}</span>` : ''}</div>
      ${txt ? `<div class="msg"><div class="msg-l">${ICON.msg}${t('msg_label')} · ${msgLang(ex)}</div>${esc(txt)}</div>` : `<div class="msg faint">${t('no_send')}</div>`}
      ${steps ? `<div class="steps">${steps}</div>` : ''}</div>
    ${groups ? `<div class="chips">${groups}</div>` : ''}
    ${scExtra(c)}
    ${scResult(c)}</article>`;
}
async function pageScenarios(v, args, alive) {
  v.innerHTML = skelPage(false);
  const r = await getScenarios();
  if (!alive()) return;
  if (!r || r.error) { v.innerHTML = errBox(r ? r.error : ''); return; }
  if (!r.scenarios || !r.scenarios.length) { v.innerHTML = emptyBox(ICON.info, t('no_data_h'), t('no_data_p')); return; }
  S.scData = r;
  const sc = r.scenarios;
  const act = sc.filter(c => c.goal !== 'away');
  const tot = act.reduce((a, c) => a + (mineOf(c).money_30d || 0), 0), guests = act.reduce((a, c) => a + (mineOf(c).guests || 0), 0);
  const groups = ['rival', 'life', 'us'].map((g, gi) => {
    const items = sc.filter(c => (QUESTION[c.question] || GROUP_OF[scId(c)]) === g).sort((a, b) => isOther(a) - isOther(b));
    if (!items.length) return '';
    return `<section class="group"><div class="group-h"><span class="qicon">${gi + 1}</span><h2>${t('q_' + g)}</h2><span class="n">${t('n_scen', {n: items.length})}</span></div>
      <div class="scgrid">${items.map(scCard).join('')}</div></section>`;
  }).join('');
  const rest = r.restaurants || [];
  const typeL = s => (/plov/i.test(s) ? tp('t_plov') : /fast/i.test(s) ? tp('t_fast') : s);
  const net = rest.length ? `<details class="netw"><summary>${t('network_title')}</summary><div class="card" style="margin-top:10px;padding:6px 10px"><div class="tbl-wrap"><table class="tbl">
      <thead><tr><th>${t('nt_rest')}</th><th>${t('nt_type')}</th><th class="num">${t('nt_branches')}</th><th class="num">${t('nt_orders')}</th><th class="num">${t('nt_guests')}</th><th class="num">${t('nt_price')}</th></tr></thead>
      <tbody>${rest.map(x => `<tr><td>${x.home ? `<b>${esc(plainName(x.restaurant))}</b> <span class="faint small">${t('nt_home')}</span>` : esc(plainName(x.restaurant))}</td><td>${esc(typeL(x.type || ''))}</td>
        <td class="num">${esc(num(x.branches))}</td><td class="num">${esc(num(x.orders))}</td><td class="num">${esc(num(x.guests))}</td>
        <td class="num">${x.home ? '—' : x.price_vs_home == null ? `<span class="faint">${t('nt_other')}</span>` : esc((x.price_vs_home < 1 ? '−' : '+') + num(Math.abs(Math.round((x.price_vs_home - 1) * 100))) + '%')}</td></tr>`).join('')}</tbody></table></div></div></details>` : '';
  v.innerHTML = `<div class="ph"><div><h1>${t('sc_title')}</h1><div class="sub">${t('sc_sub')} ${t('sc_total', {g: num(guests), m: money(tot)})}</div></div></div>
    <div class="legend"><span><i class="key here"></i>${t('legend_here')}</span><span><i class="key else"></i>${t('legend_else')}</span><span><i class="key here big"></i>${t('legend_big')}</span></div>
    ${groups}${net}`;
  fillTimelines(v);
  if (args[0]) openGuests(args[0]);
}
async function openGuests(id) {
  const c = ((S.scData || {}).scenarios || []).find(x => String(scId(x)) === String(id)) || {id};
  history.replaceState(null, '', '#/scenarios/' + id);
  const title = `<span class="num-badge" style="margin-right:8px;vertical-align:2px">${esc(id)}</span>${esc(scTitle(c))}`;
  const foot = `<div class="d-foot">${ICON.shield}${t('dr_privacy')}</div>`;
  const onClose = () => { if (S.route.name === 'scenarios') history.replaceState(null, '', '#/scenarios'); };
  const mine = drawerSeq + 1;
  openDrawer(drawerHead(title, esc(tp('loading'))) + `<div class="d-body"><div class="skel" style="height:70px;margin:12px 0"></div><div class="skel" style="height:70px;margin:12px 0"></div><div class="skel" style="height:70px;margin:12px 0"></div></div>` + foot, onClose);
  const r = await api(`scenarios/${encodeURIComponent(id)}/guests?limit=20`);
  const d = $('#drawer');
  if (d.hidden || d._seq !== mine || !d.querySelector('.d-body')) return;
  if (!r || r.error) { d.querySelector('.d-body').innerHTML = errBox(r ? r.error : ''); return; }
  const rows = Array.isArray(r.rows) ? r.rows : Array.isArray(r.guests) ? r.guests : [];
  const total = typeof r.guests === 'number' ? r.guests : c.guests || rows.length;
  d.querySelector('.d-head .sub').textContent = tp('dr_sub', {n: num(total), k: rows.length});
  d.querySelector('.d-body').innerHTML = rows.length ? rows.map(g => {
    const o = typeof g.offer === 'object' ? g.offer : null;
    return `<div class="g-row"><div class="g-top"><span class="ref">${esc(g.guest_ref || g.net_ref || '—')}</span><span class="chip">${esc(reachLabel(g.reach))}</span>
        ${g.group && I18N.en['grp_' + g.group] ? `<span class="chip">${t('grp_' + g.group)}</span>` : ''}
        <span class="money">${esc(money(g.money_30d))} <small>${t('per_month')}</small></span></div>
      ${g.reason ? `<div class="g-reason">${esc(g.reason)}</div>` : ''}
      ${o || g.offer ? `<div class="g-offer"><b>${t('offer')}:</b> ${esc(o ? offerText(o, g.offer_label) : String(g.offer))}</div>` : ''}</div>`;
  }).join('') : `<div class="empty"><p>${t('dr_empty')}</p></div>`;
}

// ================================================================== page: campaigns
const STATUS = s => `<span class="pill ${esc(s)}">${t('st_' + (I18N.en['st_' + s] ? s : 'draft'))}</span>`;
const scBadges = ids => `<span class="chips">${(ids || []).map(i => `<span class="num-badge" data-tip="${esc(scTitle({id: i}))}">${esc(i)}</span>`).join('')}</span>`;
function resCell(c) {
  const r = c.result || {};
  if (r.status === 'measured' && r.lift_pp != null) return `<span class="res-cell"><b>${esc(pp(r.lift_pp))}</b>${r.kept_uzs != null ? `<br><span class="faint small">${t('kept')} ${esc(money(r.kept_uzs))}</span>` : ''}</span>`;
  return `<span class="faint small">${t('res_wait_short')}</span>`;
}
async function pageCampaigns(v, args, alive) {
  if (args[0] && args[0] !== 'new') return campaignDetail(v, args[0], alive);
  v.innerHTML = skelPage(false);
  const r = await api('campaigns');
  if (!alive()) return;
  if (!r || r.error) { v.innerHTML = errBox(r ? r.error : ''); return; }
  const all = r.campaigns || [];
  const counts = {all: all.length};
  all.forEach(c => { counts[c.status] = (counts[c.status] || 0) + 1; });
  const list = S.cpFilter === 'all' ? all : all.filter(c => c.status === S.cpFilter);
  const seg = ['all', 'draft', 'approved', 'measured'].map(s => `<button type="button" data-filter="${s}" class="${S.cpFilter === s ? 'on' : ''}">${t('st_' + s)} <span class="faint">${counts[s] || 0}</span></button>`).join('');
  const rows = list.map(c => `<tr class="link" data-href="#/campaigns/${encodeURIComponent(c.plan_id)}" tabindex="0">
      <td><div class="cp-date">${esc(dateLong(c.created_at))}, ${esc(hhmm(c.created_at))}</div><div class="cp-id">${esc(c.plan_id)}</div></td>
      <td>${scBadges(c.scenarios)}</td><td class="num">${esc(money(c.budget_uzs))}</td>
      <td class="num">${esc(num(c.treated))}</td><td class="num">${esc(num(c.control))}</td>
      <td class="num">${esc(money(c.expected_net_uzs))}</td><td>${resCell(c)}</td><td>${STATUS(c.status)}</td></tr>`).join('');
  const cards = list.map(c => `<a class="mcard" href="#/campaigns/${encodeURIComponent(c.plan_id)}" style="color:inherit;text-decoration:none">
      <div class="row"><span class="cp-date">${esc(dateLong(c.created_at))}, ${esc(hhmm(c.created_at))}</span>${STATUS(c.status)}</div>
      <div class="row">${scBadges(c.scenarios)}</div>
      <div class="row"><span class="k">${t('col_offers')} / ${t('col_control')}</span><span>${esc(num(c.treated))} / ${esc(num(c.control))}</span></div>
      <div class="row"><span class="k">${t('col_budget')}</span><span>${esc(money(c.budget_uzs))}</span></div>
      <div class="row"><span class="k">${t('col_expected')}</span><span>${esc(money(c.expected_net_uzs))}</span></div>
      <div class="row"><span class="k">${t('col_result')}</span>${resCell(c)}</div></a>`).join('');
  v.innerHTML = `<div class="ph"><div><h1>${t('cp_title')}</h1><div class="sub">${t('cp_sub')}</div></div>
      <div class="actions"><button class="btn primary" type="button" data-newcp>${ICON.plus}${t('cp_new')}</button></div></div>
    <div class="filters"><div class="seg" role="group">${seg}</div></div>
    ${list.length ? `<div class="cq"><div class="card table-desktop" style="padding:6px 10px"><div class="tbl-wrap"><table class="tbl">
      <thead><tr><th>${t('col_campaign')}</th><th>${t('col_scen')}</th><th class="num">${t('col_budget')}</th><th class="num">${t('col_offers')}</th><th class="num">${t('col_control')}</th>
      <th class="num">${t('col_expected')}</th><th>${t('col_result')}</th><th>${t('col_status')}</th></tr></thead><tbody>${rows}</tbody></table></div></div>
      <div class="cards-mobile">${cards}</div></div>`
    : emptyBox(ICON.campaigns, t('cp_empty_h'), t('cp_empty_p'))}`;
  if (args[0] === 'new') openNewCampaign();
}
async function openNewCampaign() {
  const onClose = () => { if (location.hash === '#/campaigns/new') history.replaceState(null, '', '#/campaigns'); };
  if (location.hash !== '#/campaigns/new' && S.route.name === 'campaigns') history.replaceState(null, '', '#/campaigns/new');
  openDrawer(drawerHead(t('nf_title'), t('nf_sub')) + `<div class="d-body"><div class="skel" style="height:300px;margin-top:16px"></div></div>`, onClose);
  const mine = drawerSeq;
  const [sc, st] = await Promise.all([getScenarios(), getSettings()]);
  const d = $('#drawer');
  if (d.hidden || d._seq !== mine) return;
  const maxCap = st && !st.error ? Number(st.max_discount) || 0.2 : 0.2;
  const monthly = st && !st.error ? st.budget_month_uzs : null;
  const levels = [0, 0.1, 0.15, 0.2, 0.25, 0.3].filter(x => x <= maxCap + 1e-9);
  const defLevel = levels.includes(0.2) ? 0.2 : levels[levels.length - 1];
  const budget0 = Math.min(2000000, monthly || 2000000);
  const scs = ((sc && sc.scenarios) || []).slice().sort((a, b) => (a.goal === 'away') - (b.goal === 'away') || b.money_30d - a.money_30d);
  d.querySelector('.d-body').innerHTML = `<form class="form" id="nfForm" style="padding-top:16px">
    <div class="field"><label for="nfBudget">${t('nf_budget')}</label>
      <div class="affix"><input class="inp" id="nfBudget" inputmode="numeric" autocomplete="off" value="${esc(num(budget0))}"><span class="sfx">${t('som')}</span></div>
      <div class="chips">${[1e6, 2e6, 5e6].filter(x => !monthly || x <= monthly).map(x => `<button type="button" class="chip" data-preset="${x}" style="cursor:pointer">${esc(money(x))}</button>`).join('')}</div>
      <div class="help">${t('nf_budget_h', {m: monthly ? money(monthly) : '—'})}</div></div>
    <div class="field"><span class="flabel">${t('nf_sc')}</span><div class="checks">${scs.map(c => `<label class="check"><input type="checkbox" name="sc" value="${scId(c)}">
      <span class="num-badge">${scId(c)}</span><span>${esc(scTitle(c))}</span><span class="c-m">${esc(money(c.money_30d))}</span></label>`).join('')}</div>
      <div class="help">${t('nf_sc_h')}</div></div>
    <div class="field"><span class="flabel">${t('nf_maxd')}</span><div class="seg" id="nfLevel">${levels.map(x => `<button type="button" data-level="${x}" class="${x === defLevel ? 'on' : ''}">${x ? Math.round(x * 100) + '%' : t('nf_rem')}</button>`).join('')}</div></div>
    <div class="notice">${ICON.info}<span>${t('nf_note')}</span></div>
    <div class="form-msg bad" id="nfMsg" hidden></div>
    <div><button class="btn primary" type="submit" id="nfSubmit">${t('nf_submit')}</button></div></form>`;
  const form = $('#nfForm');
  const inp = $('#nfBudget');
  inp.addEventListener('blur', () => { const n = Number(inp.value.replace(/\D/g, '')); if (n) inp.value = num(n); });
  form.addEventListener('click', e => {
    const p = e.target.closest('[data-preset]');
    if (p) inp.value = num(Number(p.dataset.preset));
    const l = e.target.closest('[data-level]');
    if (l) form.querySelectorAll('[data-level]').forEach(b => b.classList.toggle('on', b === l));
  });
  form.addEventListener('submit', async e => {
    e.preventDefault();
    const btn = $('#nfSubmit'), msg = $('#nfMsg');
    const body = {budget_uzs: Number(inp.value.replace(/\D/g, '')) || budget0,
      scenarios: [...form.querySelectorAll('input[name=sc]:checked')].map(x => Number(x.value)),
      max_discount: Number((form.querySelector('[data-level].on') || {}).dataset?.level ?? defLevel)};
    msg.hidden = true;
    busyBtn(btn, tp('nf_wait'));
    const r = await api('campaigns/plan', {method: 'POST', body});
    if (!r || r.error || !r.plan_id) { freeBtn(btn); msg.hidden = false; msg.textContent = (r && r.error) || tp('err_generic'); return; }
    invalidate('today');
    drawerClose = null;
    closeDrawer();
    location.hash = '#/campaigns/' + encodeURIComponent(r.plan_id);
  });
}
function overallCi(r) {
  const ci = r.ci || r.lift_ci95_pp;
  if (ci && ci.length === 2) return {lo: ci[0], hi: ci[1], est: false};
  const nt = r.treated, nc = r.control, a = r.ordered_treated, b = r.ordered_control;
  if (!nt || !nc || a == null || b == null) return null;
  const se = Math.sqrt(a * (1 - a) / nt + b * (1 - b) / nc) * 100, d = (a - b) * 100;
  return {lo: Math.round((d - 1.96 * se) * 10) / 10, hi: Math.round((d + 1.96 * se) * 10) / 10, est: true};
}
function resultCard(d) {
  const r = d.result || {};
  if (r.status !== 'measured') {
    return `<div class="card"><div class="sh-row"><div><h3>${t('res_title')}</h3></div></div>
      <div class="empty" style="padding:18px 10px 10px"><div class="ic">${ICON.clock}</div><h3>${t('res_wait_h')}</h3><p>${t('res_wait_p', {c: num(d.control)})}</p>
</div></div>`;
  }
  const ci = overallCi(r);
  const by = r.by_scenario || {};
  const items = Object.entries(by).filter(([, x]) => x.lift_pp != null && x.lift_ci95_pp).map(([k, x]) => ({
    id: k, label: scTitle({id: k, title: x.title}), lift: x.lift_pp, lo: x.lift_ci95_pp[0], hi: x.lift_ci95_pp[1], proven: x.proven,
    tip: `${scTitle({id: k, title: x.title})}: ${pp(x.lift_pp)} (95%: ${pp(x.lift_ci95_pp[0])} … ${pp(x.lift_ci95_pp[1])}) · ${tp('with_offer')} ${pct(x.ordered_treated)} (${num(x.treated)}) · ${tp('control')} ${pct(x.ordered_control)} (${num(x.control)})`,
  })).sort((a, b) => b.lift - a.lift);
  const held = Object.values(by).find(x => x.held != null);
  return `<div class="card"><div class="sh-row"><div><h3>${t('res_title')}</h3><div class="card-sub">${t('res_sub')}</div></div>
      ${r.proven != null && r.scenarios_measured ? `<span class="proven">✓ ${t('lr_proven', {p: r.proven, n: r.scenarios_measured})}</span>` : ''}</div>
    <div class="res-grid">
      <div><div class="blk-l">${t('res_ordered')}</div>${resultBars(r, {withOffer: tp('with_offer'), control: tp('control')}, F)}</div>
      <div><div class="blk-l">${t('res_lift')}</div><div class="big">${esc(pp(r.lift_pp))}</div>
        ${ci ? `<div class="big-note">${t(ci.est ? 'res_ci_est' : 'res_ci', {a: pp(ci.lo), b: pp(ci.hi)})}</div>${ciRange(r.lift_pp, ci.lo, ci.hi, {lift: tp('lift')}, F)}` : ''}</div>
      <div><div class="blk-l">${t('res_kept')}</div><div class="big">${esc(money(r.kept_uzs))}</div><div class="big-note">${t('res_kept_n')}</div></div>
    </div>
    ${items.length ? `<div style="margin-top:22px"><div class="blk-l" style="color:var(--text-2);font-size:13px;font-weight:500">${t('res_by')}</div>${forest(items, {proven: tp('proven'), noEffect: tp('no_effect')}, F)}</div>` : ''}
    ${held ? `<div class="extra" style="margin-top:10px"><span class="num-badge" style="margin-right:6px">21</span>${t('held_short', {n: num(held.held), p: pct(held.ordered_while_held), v: money(held.spend_avoided_uzs)})}</div>` : ''}
  </div>`;
}
function offerCell(o) {
  const s = String(o.offer || ''), i = s.indexOf(': ');
  return i > 0 ? `<span class="faint small">${esc(scTitle({id: o.scenario, title: s.slice(0, i)}))}</span><br>${esc(s.slice(i + 2))}` : esc(s);
}
function renderCampaign(v, d) {
  const f = d.forecast || {};
  const share = d.treated + d.control ? d.control / (d.treated + d.control) : null;
  const by = d.by_scenario || [];
  const rby = (d.result || {}).by_scenario || {};
  const measured = (d.result || {}).status === 'measured';
  const actions = [];
  if (d.status === 'draft') actions.push(`<button class="btn primary" type="button" data-approve>${ICON.check}${t('approve')}</button>`);
  actions.push(d._mock ? `<button class="btn" type="button" data-csv>${ICON.download}${t('download')}</button>`
    : `<a class="btn" href="${esc(d.send_list_url || '#')}" download>${ICON.download}${t('download')}</a>`);
  const notice = d.status === 'approved' ? `<div class="notice">${ICON.shield}<span>${t('dry_note')}${d.approved_at ? ` <span class="faint">· ${t('approved_at', {d: dateTime(d.approved_at)})}</span>` : ''}</span></div>`
    : measured && d.result.scenarios_measured ? `<div class="notice good">${ICON.check}<span>${t('measured_note', {p: d.result.proven ?? 0, n: d.result.scenarios_measured})}</span></div>` : '';
  const tile = (l, val, n) => `<div class="tile"><div class="label">${l}</div><div class="value">${val}</div>${n ? `<div class="note">${n}</div>` : ''}</div>`;
  const tiles = [
    tile(t('k_treated'), esc(num(d.treated)), t('k_treated_n')),
    tile(t('k_control'), esc(num(d.control)), t('k_control_n', {p: share != null ? pct(share) : '—'})),
    d.held ? tile(t('k_held'), esc(num(d.held)), t('k_held_n')) : '',
    tile(t('k_expected'), moneyHtml(f.net_expected ?? d.expected_net_uzs), [f.net_p10 != null ? tp('k_expected_n', {a: money(f.net_p10), b: money(f.net_p90)}) : '',
      f.chance_pays_off != null ? tp('k_chance', {p: pct(f.chance_pays_off)}) : ''].filter(Boolean).map(esc).join(' · ')),
    f.extra_orders != null ? tile(t('k_extra'), esc(num(f.extra_orders)), f.extra_orders_p10 != null ? t('k_extra_n', {a: num(f.extra_orders_p10), b: num(f.extra_orders_p90)}) : '') : '',
    f.spend_expected != null ? tile(t('k_spend'), moneyHtml(f.spend_expected), t('k_spend_n', {b: money(d.budget_uzs)})) : '',
  ].filter(Boolean);
  const totals = by.reduce((a, b) => ({tr: a.tr + (b.treated || 0), co: a.co + (b.control || 0), sp: a.sp + (b.expected_spend_uzs || 0), ga: a.ga + (b.expected_gain_uzs || 0)}), {tr: 0, co: 0, sp: 0, ga: 0});
  const byRows = by.map(b => {
    const m = rby[b.scenario] || {};
    return `<tr><td><span class="num-badge" style="margin-right:8px">${esc(b.scenario)}</span>${esc(scTitle({id: b.scenario, title: b.title}))}</td>
      <td class="num">${b.held ? `<span class="faint">${t('held_n', {n: num(b.held)})}</span>` : esc(num(b.treated))}</td><td class="num">${b.held ? '—' : esc(num(b.control))}</td>
      <td class="num">${b.held ? '—' : esc(money(b.expected_spend_uzs))}</td><td class="num">${b.held ? '—' : esc(money(b.expected_gain_uzs))}</td>
      ${measured ? `<td class="num">${m.lift_pp != null ? `<b>${esc(pp(m.lift_pp))}</b>${m.proven ? ' <span class="ok-mark">✓</span>' : ''}<br><span class="faint small">${m.lift_ci95_pp ? esc(`${pp(m.lift_ci95_pp[0])} … ${pp(m.lift_ci95_pp[1])}`) : ''}</span>` : '—'}</td>` : ''}</tr>`;
  }).join('');
  const byCards = by.map(b => {
    const m = rby[b.scenario] || {};
    const row = (k, val) => `<div class="row"><span class="k">${k}</span><span>${val}</span></div>`;
    return `<div class="mcard"><div class="row" style="justify-content:flex-start"><span class="num-badge">${esc(b.scenario)}</span><b style="font-weight:600">${esc(scTitle({id: b.scenario, title: b.title}))}</b></div>
      ${b.held ? `<div class="small faint">${t('held_n', {n: num(b.held)})}</div>` : row(t('col_offers') + ' / ' + t('col_control'), `${esc(num(b.treated))} / ${esc(num(b.control))}`) +
        row(t('col_spend'), esc(money(b.expected_spend_uzs))) + row(t('col_gain'), esc(money(b.expected_gain_uzs)))}
      ${measured && m.lift_pp != null ? row(t('col_lift'), `<b>${esc(pp(m.lift_pp))}</b>${m.proven ? ' <span class="ok-mark">✓</span>' : ''}`) : ''}</div>`;
  }).join('') + (by.length ? `<div class="mcard total"><div class="row"><b>${t('total')}</b><span></span></div>
      <div class="row"><span class="k">${t('col_offers')} / ${t('col_control')}</span><span>${esc(num(totals.tr))} / ${esc(num(totals.co))}</span></div>
      <div class="row"><span class="k">${t('col_spend')}</span><span>${esc(money(totals.sp))}</span></div><div class="row"><span class="k">${t('col_gain')}</span><span>${esc(money(totals.ga))}</span></div></div>` : '');
  const offers = d.offers || [];
  const offRows = offers.map(o => `<tr><td class="ref">${esc(o.guest_ref || '—')}</td><td>${offerCell(o)}</td><td>${o.code ? `<code>${esc(o.code)}</code>` : '<span class="faint">—</span>'}</td>
      <td style="white-space:nowrap">${esc(dateTime(o.send_at))}</td><td class="msgcell">${esc(msgText(o))}</td></tr>`).join('');
  const offCards = offers.map(o => `<div class="mcard"><div class="row"><span class="ref mono small">${esc(o.guest_ref || '—')}</span>${o.code ? `<code>${esc(o.code)}</code>` : ''}</div>
      <div class="small">${offerCell(o)}</div><div class="row"><span class="k">${t('col_send')}</span><span>${esc(dateTime(o.send_at))}</span></div>
      <div class="msgtxt">${esc(msgText(o))}</div></div>`).join('');
  const rules = Object.entries(d.rules || {}).map(([k, val]) => `<div><b>${t(I18N.en['rule_' + k] ? 'rule_' + k : k)}</b>${typeof val === 'boolean' ? t(val ? 'yes' : 'no') : typeof val === 'number' && val > 0 && val < 1 ? esc(pct(val)) : esc(val)}</div>`).join('');
  v.innerHTML = `<a class="back" href="#/campaigns">${ICON.back}${t('back_campaigns')}</a>
    <div class="detail-head"><div><h1>${t('cp_of', {d: dateLong(d.created_at)})} ${STATUS(d.status)}</h1>
        <div class="sub">${esc(hhmm(d.created_at))} · ${t('budget_x', {v: money(d.budget_uzs)})} · <span class="cp-id">${esc(d.plan_id)}</span></div></div>
      <div class="actions" style="display:flex;gap:8px;flex-wrap:wrap">${actions.join('')}</div></div>
    ${notice}${d.frequency_capped ? `<div class="notice">${ICON.info}<span>${t('fc_note', {n: num(d.frequency_capped)})}</span></div>` : ''}
    <div class="tiles t${tiles.length}">${tiles.join('')}</div>
    <div class="section">${resultCard(d)}</div>
    <div class="section"><h2>${t('by_title')}</h2><div class="cq" style="margin-top:10px"><div class="card table-desktop" style="padding:6px 10px"><div class="tbl-wrap"><table class="tbl">
      <thead><tr><th>${t('col_sc')}</th><th class="num">${t('col_offers')}</th><th class="num">${t('col_control')}</th><th class="num">${t('col_spend')}</th><th class="num">${t('col_gain')}</th>${measured ? `<th class="num">${t('col_lift')}</th>` : ''}</tr></thead>
      <tbody>${byRows}</tbody><tfoot><tr><td>${t('total')}</td><td class="num">${esc(num(totals.tr))}</td><td class="num">${esc(num(totals.co))}</td><td class="num">${esc(money(totals.sp))}</td><td class="num">${esc(money(totals.ga))}</td>${measured ? '<td></td>' : ''}</tr></tfoot></table></div></div><div class="cards-mobile">${byCards}</div></div></div>
    ${offers.length ? `<div class="section"><h2>${t('offers_title')}</h2><div class="sub">${t('offers_sub', {n: offers.length})}</div>
      <div class="cq"><div class="card table-desktop" style="padding:6px 10px"><div class="tbl-wrap"><table class="tbl"><thead><tr><th>${t('col_guest')}</th><th>${t('col_offer')}</th><th>${t('col_code')}</th><th>${t('col_send')}</th><th>${t('col_message')} · ${msgLang({text_ru: 1})}</th></tr></thead>
      <tbody>${offRows}</tbody></table></div></div><div class="cards-mobile">${offCards}</div></div></div>` : ''}
    ${rules ? `<div class="section"><h2>${t('rules_title')}</h2><div class="card" style="margin-top:10px"><div class="rules">${rules}</div>${d.measurement ? `<p class="small faint" style="margin:14px 0 0">${esc(d.measurement)}</p>` : ''}</div></div>` : ''}`;
  v._campaign = d;
}
async function campaignDetail(v, id, alive) {
  v.innerHTML = skelPage();
  const d = await api('campaigns/' + encodeURIComponent(id));
  if (!alive()) return;
  if (!d || d.error) { v.innerHTML = `<a class="back" href="#/campaigns">${ICON.back}${t('back_campaigns')}</a>` + errBox(d ? d.error : ''); return; }
  renderCampaign(v, d);
}
async function approveCampaign(btn) {
  const d = $('#view')._campaign;
  if (!d) return;
  busyBtn(btn, tp('approving'));
  const r = await api(`campaigns/${encodeURIComponent(d.plan_id)}/approve`, {method: 'POST', body: {}});
  if (!r || r.error) { freeBtn(btn); toast((r && r.error) || tp('err_generic'), false); return; }
  toast(tp('approved_toast'));
  invalidate('today');
  const fresh = await api('campaigns/' + encodeURIComponent(d.plan_id));
  if (S.route.name === 'campaigns' && S.route.args[0] === d.plan_id) renderCampaign($('#view'), fresh && !fresh.error ? fresh : {...d, status: 'approved', approved_at: new Date().toISOString()});
}

// ================================================================== page: chat
function msgHtml(m) {
  if (m.role === 'user') return `<div class="m user"><div class="bubble">${esc(m.content)}</div></div>`;
  const chips = m.steps.length ? `<div class="toolchips">${m.steps.map(s => `<span class="toolchip">${s.done ? ICON.check : '<span class="spin"></span>'}${esc(I18N[S.lang]['tool_' + s.name] ? tp('tool_' + s.name) : s.label)}</span>`).join('')}</div>` : '';
  return `<div class="m bot"><span class="avatar">${ICON.mark}</span><div class="body">${chips}
    ${m.pending && !m.content && !m.error ? `<div class="status-line"><span class="spin"></span>${esc(m.status || tp('ch_working'))}</div>` : ''}
    ${m.content ? `<div class="bubble md">${md(m.content)}</div>` : ''}${m.error ? `<div class="bubble err">${esc(m.error)}</div>` : ''}</div></div>`;
}
function renderMsgs() {
  const box = $('#msgs');
  if (!box) return;
  const msgs = S.chat.msgs;
  box.innerHTML = msgs.length ? msgs.map(msgHtml).join('') : `<div class="chat-empty"><span class="avatar">${ICON.mark}</span><h2>${t('ch_empty_h')}</h2><p>${t('ch_empty_p')}</p>
    <div class="suggest">${[1, 2, 3, 4].map(i => `<button type="button" data-ask="${t('ch_s' + i)}">${ICON.spark}<span>${t('ch_s' + i)}</span></button>`).join('')}</div></div>`;
  const nb = $('#chatNew');
  if (nb) { nb.hidden = !msgs.length; nb.disabled = S.chat.busy; }
  const sb = $('#chatSend');
  if (sb) sb.disabled = S.chat.busy;
  if (msgs.length) requestAnimationFrame(() => window.scrollTo({top: document.documentElement.scrollHeight, behavior: 'smooth'}));
}
async function sendChat(text) {
  text = String(text || '').trim();
  if (!text || S.chat.busy) return;
  const history = S.chat.msgs.filter(m => m.content && !m.error).map(m => ({role: m.role, content: m.content}));
  S.chat.msgs.push({role: 'user', content: text});
  const m = {role: 'assistant', content: '', steps: [], status: '', pending: true, error: ''};
  S.chat.msgs.push(m);
  S.chat.busy = true;
  renderMsgs();
  const done = () => { m.pending = false; m.steps.forEach(s => { s.done = true; }); S.chat.busy = false; renderMsgs(); };
  try {
    await chatStream({message: text, history, lang: S.lang}, ev => {
      if (ev.type === 'status') m.status = '';
      else if (ev.type === 'tool') { m.steps.forEach(s => { s.done = true; }); m.steps.push({name: ev.name || '', label: ev.label || ev.name || '…', done: false}); }
      else if (ev.type === 'answer') { m.content = ev.text || ''; m.steps.forEach(s => { s.done = true; }); }
      else if (ev.type === 'error') m.error = ev.text || tp('err_generic');
      else if (ev.type === 'done') { done(); return; }
      renderMsgs();
    });
  } catch (e) {
    m.error = e.message || tp('err_generic');
  }
  if (m.pending) {
    if (!m.content && !m.error) m.error = tp('err_generic');
    done();
  }
}
async function pageChat(v) {
  v.innerHTML = `<div class="chat"><div class="chat-head"><div><h1>${t('ch_title')}</h1><div class="sub">${t('ch_sub')}</div></div>
      <button class="btn sm" type="button" id="chatNew" hidden>${ICON.plus}${t('ch_new')}</button></div>
    <div class="msgs" id="msgs" aria-live="polite"></div>
    <div class="composer"><form id="chatForm"><textarea id="chatInput" rows="1" placeholder="${t('ch_placeholder')}" aria-label="${t('ch_placeholder')}"></textarea>
      <button class="btn primary send" type="submit" id="chatSend" aria-label="${t('ch_send')}">${ICON.send}</button></form>
      <div class="hint">${t('ch_hint')}</div></div></div>`;
  const ta = $('#chatInput');
  const grow = () => { ta.style.height = 'auto'; ta.style.height = Math.min(160, ta.scrollHeight) + 'px'; };
  ta.addEventListener('input', grow);
  ta.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); $('#chatForm').requestSubmit(); } });
  $('#chatForm').addEventListener('submit', e => { e.preventDefault(); const txt = ta.value; if (!txt.trim() || S.chat.busy) return; ta.value = ''; grow(); sendChat(txt); });
  renderMsgs();
  if (!S.chat.msgs.length && matchMedia('(min-width: 921px)').matches) ta.focus();
}

// ================================================================== page: settings
async function pageSettings(v, args, alive) {
  v.innerHTML = skelPage(false);
  const [st, me] = await Promise.all([getSettings(), getMe()]);
  if (!alive()) return;
  if (!st || st.error) { v.innerHTML = errBox(st ? st.error : ''); return; }
  const pcti = x => Math.round((Number(x) || 0) * 100);
  const win = (st.send_window || [9, 18]).map(h => String(h).padStart(2, '0') + ':00').join(' – ');
  const ch = st.channels || {};
  const connected = (st.delever && st.delever.connected) || (me && me.delever_connected);
  const field = (id, label, help, val, sfx, attrs = '') => `<div class="field"><label for="${id}">${label}</label>
    <div class="affix"><input class="inp" id="${id}" value="${esc(val)}" ${attrs}><span class="sfx">${sfx}</span></div><div class="help">${help}</div></div>`;
  v.innerHTML = `<div class="ph"><div><h1>${t('set_title')}</h1><div class="sub">${t('set_sub')}</div></div></div>
    <div class="settings-grid">
      <form class="card" id="setForm"><h3>${t('g_limits')}</h3><div class="card-sub">${t('g_limits_sub')}</div>
        <div class="form" style="margin-top:18px">
          <div class="grid2">
            ${field('sBudget', t('f_budget'), t('f_budget_h'), num(st.budget_month_uzs), t('som'), 'inputmode="numeric" autocomplete="off"')}
            ${field('sMaxd', t('f_maxd'), t('f_maxd_h'), pcti(st.max_discount), '%', 'type="number" min="0" max="50" step="1"')}
            ${field('sMargin', t('f_margin'), t('f_margin_h'), pcti(st.margin_floor), '%', 'type="number" min="0" max="90" step="1"')}
            ${field('sFreq', t('f_freq'), t('f_freq_h', {n: st.freq_cap_days}), st.freq_cap_days, t('days'), 'type="number" min="1" max="60" step="1"')}
            ${field('sControl', t('f_control'), t('f_control_h'), pcti(st.control_share), '%', 'type="number" min="2" max="50" step="1"')}
            <div class="field"><label for="sWindow" class="lock">${ICON.lock}${t('f_window')}</label>
              <input class="inp" id="sWindow" value="${esc(win)}" readonly aria-readonly="true"><div class="help">${t('f_window_h')}</div></div>
          </div>
          <div class="field"><span class="flabel">${t('f_channels')}</span>
            <div><label class="toggle"><span><b style="font-weight:600">${t('ch_telegram')}</b><br><span class="faint small">${t('ch_telegram_h')}</span></span>
              <span class="switch"><input type="checkbox" id="sTg" ${ch.telegram ? 'checked' : ''}><span></span></span></label>
            <label class="toggle"><span><b style="font-weight:600">${t('ch_sms')}</b><br><span class="faint small">${t('ch_sms_h')}</span></span>
              <span class="switch"><input type="checkbox" id="sSms" ${ch.sms ? 'checked' : ''}><span></span></span></label></div></div>
          <div style="display:flex;align-items:center;gap:12px"><button class="btn primary" type="submit" id="setSave">${t('save')}</button><span class="form-msg" id="setMsg"></span></div>
        </div></form>
      <div class="stack">
        <div class="card"><h3>${t('g_delever')}</h3>
          <div class="conn"><span class="logo">D</span><div><b>Delever</b><div class="small ${connected ? 'good' : 'faint'}">${connected ? t('delever_on') : t('delever_sim')}</div></div>
            ${connected ? '<span class="pill measured" style="margin-left:auto">' + t('delever_on') + '</span>' : ''}</div>
          ${connected ? '' : `<div class="signin-wait"><button class="btn" type="button" disabled aria-disabled="true">${t('signin_btn')}</button>
            <span class="pill draft">${t('signin_wait')}</span></div>
          <p class="small faint" style="margin:8px 0 14px">${t('signin_note')}</p>`}
          <p class="small muted" style="margin:0 0 14px">${t('delever_pilot')}</p>
          <form class="form" id="pilotForm" style="gap:12px">
            <div class="field"><label for="pRest">${t('f_rest')}</label><input class="inp" id="pRest" autocomplete="organization" required maxlength="120"></div>
            <div class="pilot-row">
              <div class="field"><label for="pName">${t('f_contact')}</label><input class="inp" id="pName" autocomplete="name" maxlength="80"></div>
              <div class="field"><label for="pPhone">${t('f_phone')}</label><input class="inp" id="pPhone" type="tel" inputmode="tel" autocomplete="tel" placeholder="+998 00 000 00 00" maxlength="20"></div></div>
            <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap"><button class="btn primary" type="submit" id="pSend">${t('send_request')}</button><span class="form-msg" id="pMsg"></span></div>
          </form></div>
        <div class="card"><h3>${t('g_pay')}</h3>
          <div class="conn"><span class="logo" style="color:var(--accent)">C</span><div><b>${t('pay_click')}</b><div class="small faint">${t('pay_note')}</div>
            <span class="pill draft" style="margin-top:8px">${t('soon')}</span></div></div></div>
        <div class="card"><h3 style="display:flex;align-items:center;gap:8px">${ICON.shield.replace('<svg', '<svg style="width:18px;height:18px;color:var(--good)"')}${t('g_privacy')}</h3>
          <p class="small muted" style="margin:8px 0 0">${t('privacy_text')}</p></div>
      </div></div>`;
  const budgetEl = $('#sBudget');
  budgetEl.addEventListener('blur', () => { const n = Number(budgetEl.value.replace(/\D/g, '')); if (n) budgetEl.value = num(n); });
  $('#sFreq').addEventListener('input', e => { e.target.closest('.field').querySelector('.help').textContent = tp('f_freq_h', {n: e.target.value || '—'}); });
  $('#setForm').addEventListener('submit', async e => {
    e.preventDefault();
    const btn = $('#setSave'), msg = $('#setMsg');
    const body = {budget_month_uzs: Number(budgetEl.value.replace(/\D/g, '')) || 0, max_discount: Number($('#sMaxd').value) / 100,
      margin_floor: Number($('#sMargin').value) / 100, freq_cap_days: Number($('#sFreq').value) || 7, control_share: Number($('#sControl').value) / 100,
      channels: {telegram: $('#sTg').checked, sms: $('#sSms').checked}};
    busyBtn(btn, tp('saving'));
    msg.textContent = '';
    const r = await api('settings', {method: 'POST', body});
    freeBtn(btn);
    if (!r || r.error) { msg.className = 'form-msg bad'; msg.textContent = (r && r.error) || tp('err_generic'); return; }
    cache.settings = Promise.resolve(r);
    budgetEl.value = num(r.budget_month_uzs);
    $('#sMaxd').value = pcti(r.max_discount);
    $('#sMargin').value = pcti(r.margin_floor);
    $('#sFreq').value = r.freq_cap_days;
    $('#sControl').value = pcti(r.control_share);
    msg.className = 'form-msg good';
    msg.textContent = '✓ ' + tp('saved');
    toast(tp('saved'));
  });
  $('#pilotForm').addEventListener('submit', async e => {
    e.preventDefault();
    const btn = $('#pSend'), msg = $('#pMsg');
    const body = {restaurant: $('#pRest').value.trim(), contact_name: $('#pName').value.trim(), phone: $('#pPhone').value.trim()};
    if (!body.restaurant || body.phone.replace(/[^\d]/g, '').length < 7) { msg.className = 'form-msg bad'; msg.textContent = tp('req_error'); return; }
    busyBtn(btn, tp('loading'));
    const r = await api('pilot-request', {method: 'POST', body});
    freeBtn(btn);
    if (!r || r.error || r.ok === false) { msg.className = 'form-msg bad'; msg.textContent = (r && r.error) || tp('req_error'); return; }
    e.target.reset();
    msg.className = 'form-msg good';
    msg.textContent = '✓ ' + tp('request_sent');
  });
}

// ================================================================== global events, boot
function bind() {
  document.addEventListener('click', e => {
    const el = e.target;
    const lang = el.closest('#langs [data-lang]');
    if (lang) { setLang(lang.dataset.lang); return; }
    if (el.closest('#menuBtn')) { app().classList.contains('nav-open') ? closeNav() : openNav(); return; }
    if (el.closest('#scrim') || el.closest('.nav a')) closeNav();
    if (el.closest('[data-close]') || el.closest('#drawerScrim')) { closeDrawer(); return; }
    if (el.closest('[data-retry]')) { invalidate('me', 'scenarios', 'settings', 'today'); renderTop(); route(true); return; }
    const plan = el.closest('[data-plan]');
    if (plan) { planScenario(plan); return; }
    if (el.closest('[data-newcp]')) { openNewCampaign(); return; }
    const ap = el.closest('[data-approve]');
    if (ap) { approveCampaign(ap); return; }
    if (el.closest('[data-csv]')) {
      const d = $('#view')._campaign;
      if (d) csvDownload(`refill_${d.plan_id}.csv`, [['guest_ref', 'reach', 'send_at', 'code', 'offer', 'valid_until', 'text_uz', 'text_ru'],
        ...(d.offers || []).map(o => [o.guest_ref, o.reach, o.send_at, o.code, o.offer, o.valid_until, o.text_uz, o.text_ru])]);
      return;
    }
    const filter = el.closest('[data-filter]');
    if (filter) { S.cpFilter = filter.dataset.filter; route(true); return; }
    const ask = el.closest('[data-ask]');
    if (ask) { sendChat(ask.dataset.ask); return; }
    if (el.closest('#chatNew')) { if (!S.chat.busy) { S.chat.msgs = []; renderMsgs(); $('#chatInput')?.focus(); } return; }
    const row = el.closest('tr[data-href]');
    if (row) { location.hash = row.dataset.href; return; }
    const card = el.closest('.sc[data-sc]');
    if (card && !el.closest('.tl-dot')) openGuests(card.dataset.sc);
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') { if (!$('#drawer').hidden) closeDrawer(); else closeNav(); hideTip(); }
    if ((e.key === 'Enter' || e.key === ' ') && e.target.matches('.sc[data-sc], tr[data-href]')) {
      e.preventDefault();
      if (e.target.matches('tr[data-href]')) location.hash = e.target.dataset.href; else openGuests(e.target.dataset.sc);
    }
  });
  document.addEventListener('pointerover', e => { const el = e.target.closest && e.target.closest('[data-tip]'); if (el) showTip(el); });
  document.addEventListener('pointerout', e => { const el = e.target.closest && e.target.closest('[data-tip]'); if (el && !el.contains(e.relatedTarget)) hideTip(); });
  document.addEventListener('focusin', e => { const el = e.target.closest && e.target.closest('[data-tip]'); if (el) showTip(el); else hideTip(); });
  window.addEventListener('scroll', hideTip, {passive: true});
  let rt = null, lastW = window.innerWidth;
  window.addEventListener('resize', () => {
    clearTimeout(rt);
    rt = setTimeout(() => { if (window.innerWidth !== lastW && S.route.name === 'scenarios') fillTimelines($('#view')); lastW = window.innerWidth; }, 150);
  });
  window.addEventListener('hashchange', () => route());
}

document.documentElement.lang = S.lang;
bind();
renderNav();
renderTop();
route();
