"""Starter projects for ``virasta new``.

Each template is a small folder: a Markdown source, optional ``refs.bib`` and a
generated ``assets/sample.png`` chart so the first build already has a figure,
a table, citations and proper RTL front matter.  Templates are data, not code;
the files are never overwritten unless ``--force`` is given.
"""

from __future__ import annotations

import io
import math
from pathlib import Path

from PIL import Image, ImageDraw

_HEADER = """---
rtl: true
font_size: 12
line_spacing: 1.5
"""

_REFS_BIB = """@book{proakis2008,
  author    = {John G. Proakis and Masoud Salehi},
  title     = {Digital Communications},
  publisher = {McGraw-Hill},
  year      = {2008},
  edition   = {5}
}

@article{shannon1948,
  author    = {Claude E. Shannon},
  title     = {A Mathematical Theory of Communication},
  journal   = {Bell System Technical Journal},
  year      = {1948},
  volume    = {27},
  pages     = {379--423}
}

@article{knuth1984,
  author  = {Donald E. Knuth},
  title   = {Literate Programming},
  journal = {The Computer Journal},
  year    = {1984},
  volume  = {27},
  number  = {2},
  pages   = {97--111}
}
"""

_THESIS = (
    _HEADER
    + """title: عنوان پایان‌نامه شما
subject: پایان‌نامهٔ کارشناسی ارشد مهندسی کامپیوتر
author: نام دانشجو
institution: نام دانشگاه — دانشکدهٔ مهندسی
date: ۱۴۰۵
cover: true
toc: true
heading_numbers: true
list_of_figures: true
list_of_tables: true
page_numbers: "صفحه {page} از {total}"
citation_style: numeric
refs: refs.bib
---

# چکیده {#abstract .unnumbered}

این چکیدهٔ کوتاه، مسئله، روش و نتیجهٔ اصلی پایان‌نامه را در یک بند خلاصه می‌کند. برای نمونه به [@proakis2008; @knuth1984] ارجاع داده شده است.

# مقدمه {#intro}

بیان مسئله و اهمیت آن را این‌جا بنویسید. شکل @fig-sample و جدول @tbl-results تصویری از خروجی مورد انتظار می‌دهند.

# مبانی نظری {#background}

رابطهٔ اصلی مدل را بنویسید:

$$ y = f(x) + \\varepsilon $$ {#eq-model}

که در آن $y$ خروجی مشاهده‌شده و $\\varepsilon$ خطای اندازه‌گیری است [@shannon1948].

# روش انجام کار {#method}

مراحل انجام پژوهش را به صورت فهرست مرقّم بنویسید:

1. گردآوری داده‌های خام و پاک‌سازی آن‌ها.
2. پیاده‌سازی مدل و تنظیم پارامترها.
3. ارزیابی نتایج با معیارهای تعریف‌شده.

# نتایج و بحث {#results}

خروجی آزمایش‌ها در @tbl-results جمع‌بندی شده است.

| آزمایش | ورودی | خروجی | خطا |
|:--------|-------:|-------:|-----:|
| اول | ۱۰ | ۱۱٫۲ | ۰٫۲ |
| دوم | ۲۰ | ۲۱٫۵ | ۰٫۵ |
| سوم | ۳۰ | ۳۱٫۱ | ۰٫۳ |
: مقایسهٔ خروجی مدل با مقادیر مرجع {#tbl-results}

![نمودار نمونهٔ نتایج](assets/sample.png){width=120mm #fig-sample}

# نتیجه‌گیری {#conclusion}

یافته‌های اصلی را با استناد به @eq-model و @tbl-results جمع‌بندی کنید.
"""
)

_ARTICLE = (
    _HEADER
    + """title: عنوان مقاله
cover: true
authors: [{"name": "نام نویسندهٔ اول", "affiliation": "دانشگاه نمونه، دانشکدهٔ مهندسی", "email": "author@example.com", "orcid": "0000-0000-0000-0000", "corresponding": true}, {"name": "نام نویسندهٔ دوم", "affiliation": "پژوهشگاه نمونه"}]
affiliations: ["دانشگاه نمونه، دانشکدهٔ مهندسی", "پژوهشگاه نمونه"]
abstract: "چکیدهٔ مقاله در دو یا سه جمله: مسئله، روش پیشنهادی و نتیجهٔ اصلی."
keywords: "پردازش متن، ویرایش، مستندسازی"
funding: "این پژوهش با حمایت گرنت شمارهٔ ۱۲۳۴ انجام شده است."
competing_interests: "نویسندگان تعارض منافعی اعلام نمی‌کنند."
data_availability: "داده‌ها و کد در مخزن عمومی پروژه در دسترس است."
author_contributions: "نویسندهٔ اول: روش و نوشتار؛ نویسندهٔ دوم: تحلیل داده‌ها."
limitations: "محدودیت‌های پژوهش و جهت‌گیری‌های آینده را شرح دهید."
reproducibility: "تنظیمات آزمایش و جزئیات پیاده‌سازی برای بازتولید نتایج در دسترس است."
code_availability: "کد پیاده‌سازی در مخزن عمومی پروژه منتشر شده است."
date: ۱۴۰۵
margin: 22,25,22,25
citation_style: numeric
refs: refs.bib
---

# مقدمه {#intro}

اهمیت موضوع و شکاف پژوهشی را شرح دهید و کارهای پیشین را مرور کنید [@proakis2008; @shannon1948].

# روش پیشنهادی {#method}

رابطهٔ زیر مبنای روش است:

$$ z = \\frac{a}{b} $$ {#eq-ratio}

# نتایج {#results}

| شاخص | مقدار |
|:------|------:|
| دقت | ۹۶٪ |
| زمان | ۱٫۲ ثانیه |
: شاخص‌های ارزیابی {#tbl-metrics}

# نتیجه‌گیری {#conclusion}

جمع‌بندی، کارهای آینده و مقایسه با مستندسازی برنامه‌نویسی [@knuth1984].
"""
)

_ML_PAPER = (
    _HEADER
    + """title: "Paper Title: A Concise and Informative Claim"
subject: "Machine learning paper draft"
author: "First Author; Second Author"
rtl: false
lang: en-US
style: ieee
page_numbers: "{page}"
table_caption: above
citation_style: numeric
refs: refs.bib
funding: "This work was supported by grant 1234."
competing_interests: "The authors declare no competing interests."
data_availability: "The datasets used in this study are publicly available."
code_availability: "The implementation is available in the project repository."
reproducibility: "Training settings, seeds and hyperparameters are provided in the appendix."
ethics: "This study uses only public benchmark data and raises no human-subject concerns."
limitations: "The approach is evaluated on standard benchmarks; extending it to larger domain shifts remains future work."
broader_impact: "Potential benefits include more efficient scientific workflows; risks are discussed in the ethics statement."
author_contributions: "First Author: method and experiments; Second Author: analysis and writing."
---

First Author; Second Author — Department of Computer Science, Example University

# Abstract {#abstract .unnumbered}

State the problem, the proposed method, the setup and the main quantitative result in one paragraph. Mention the key baseline comparison and the main limitation [@shannon1948].

**Keywords:** machine learning, representation learning, reproducibility

# Introduction {#intro}

Introduce the task and why it matters, then summarize the gap left by prior work [@proakis2008]. End with a short list of contributions:

- We formulate the problem as a likelihood objective in @eq-loss.
- We propose a lightweight training procedure summarized in @alg-train.
- We report main results in @tbl-results and compare against strong baselines.

# Related Work {#related}

Review the closest lines of work, group them by assumption or method, and explain how this paper differs [@knuth1984; @shannon1948].

# Method {#method}

## Problem Formulation {#formulation}

Given inputs $x_i$ and targets $y_i$, train parameters $\\theta$ by minimizing the empirical loss:

$$ L(\\theta) = \\frac{1}{N} \\sum_{i=1}^{N} \\ell(f(x_i), y_i) $$ {#eq-loss}

## Proposed Approach {#approach}

Describe the model, the training objective and the inference procedure. The iterative training loop is shown in @alg-train.

```algorithm
{
  "caption": "Training procedure of the proposed method",
  "label": "alg-train",
  "lines": [
    "Input: dataset D, learning rate eta, epochs T",
    "Initialize parameters theta",
    "for t = 1 to T do",
    "    Sample a mini-batch B from D",
    "    Compute loss L(theta; B)",
    "    Update theta with the gradient of L(theta; B)",
    "end for",
    "return theta"
  ]
}
```

# Experiments {#experiments}

## Setup {#setup}

Describe datasets, splits, evaluation metrics, baselines and implementation details. Use the same metric definitions throughout the paper.

| Setting | Value |
|:--------|------:|
| Optimizer | Adam |
| Learning rate | 0.001 |
| Batch size | 64 |
: Training configuration {#tbl-setup}

## Main Results {#results}

Report the main comparison in a caption-above table and cite it as @tbl-results.

| Method | Metric A | Metric B |
|:-------|---------:|---------:|
| Baseline | 0.81 | 0.74 |
| Proposed | 0.87 | 0.80 |
: Main comparison with baseline methods {#tbl-results}

## Ablation Study {#ablation}

Remove one component at a time and report the change.

# Discussion and Limitations {#discussion}

Discuss what the results imply, when the method may fail, and which assumptions are most restrictive. State concrete limitations rather than generic caveats.

# Conclusion {#conclusion}

Summarize the contribution, the strongest evidence and the next research step in one short paragraph.
"""
)

_ML_PAPER_FA = (
    _HEADER
    + """title: "عنوان مقاله: یک ادعای کوتاه و گویا"
subject: "پیش‌نویس مقالهٔ یادگیری ماشین"
author: "نویسندهٔ اول؛ نویسندهٔ دوم"
rtl: true
lang: fa-IR
page_numbers: "{page}"
citation_style: numeric
refs: refs.bib
funding: "این پژوهش با حمایت گرنت شمارهٔ ۱۲۳۴ انجام شده است."
competing_interests: "نویسندگان تعارض منافعی اعلام نمی‌کنند."
data_availability: "داده‌های مورد استفاده در این پژوهش عمومی است."
code_availability: "کد پیاده‌سازی در مخزن عمومی پروژه در دسترس است."
reproducibility: "تنظیمات آموزش، بذرهای تصادفی و ابرپارامترها در مقاله گزارش شده‌اند."
ethics: "این پژوهش تنها از داده‌های عمومی استفاده می‌کند و نگرانی اخلاقی ندارد."
limitations: "روش پیشنهادی روی بنچمارک‌های استاندارد ارزیابی شده است؛ تعمیم به دامنه‌های بزرگ‌تر کار آینده است."
broader_impact: "مزیت اصلی، خودکارسازی سریع‌تر گردش‌کارهای پژوهشی است و ریسک‌های آن در بیانیهٔ اخلاقی آمده است."
author_contributions: "نویسندهٔ اول: روش و آزمایش‌ها؛ نویسندهٔ دوم: تحلیل و نگارش."
---

نویسندهٔ اول؛ نویسندهٔ دوم — دانشکدهٔ مهندسی کامپیوتر، دانشگاه نمونه

# چکیده {#abstract .unnumbered}

مسئله، روش پیشنهادی، تنظیمات ارزیابی و نتیجهٔ کمی اصلی را در یک پاراگراف بیان کنید و مقایسه با خط پایه را ذکر کنید [@shannon1948].

**واژگان کلیدی:** یادگیری ماشین، بازنمایی، بازتولیدپذیری

# مقدمه {#intro}

اهمیت مسئله و شکاف پژوهشی را شرح دهید و سهم‌های مقاله را فهرست کنید [@proakis2008]:

- صورت‌بندی مسئله به‌صورت تابع هدف در @eq-loss
- رویهٔ سبک آموزش در @alg-train
- مقایسهٔ نتایج اصلی در @tbl-results

# کارهای مرتبط {#related}

نزدیک‌ترین کارها را دسته‌بندی کنید و تفاوت این مقاله را توضیح دهید [@knuth1984; @shannon1948].

# روش پیشنهادی {#method}

## صورت‌بندی مسئله {#formulation}

با ورودی‌های $x_i$ و هدف‌های $y_i$، پارامترهای $\\theta$ را با کمینه‌کردن تابع زیان تجربی بیاموزید:

$$ L(\\theta) = \\frac{1}{N} \\sum_{i=1}^{N} \\ell(f(x_i), y_i) $$ {#eq-loss}

## رویهٔ پیشنهادی {#approach}

مدل، تابع هدف و رویهٔ استنتاج را شرح دهید. حلقهٔ آموزش در @alg-train آمده است.

```algorithm
{
  "caption": "رویهٔ آموزش روش پیشنهادی",
  "label": "alg-train",
  "lines": [
    "ورودی: مجموعه‌دادهٔ D، نرخ یادگیری eta، تعداد دوره‌ها T",
    "پارامترهای theta را مقداردهی اولیه کن",
    "برای t = 1 تا T تکرار کن",
    "    یک دستهٔ کوچک B از D نمونه‌برداری کن",
    "    زیان L(theta; B) را محاسبه کن",
    "    theta را با گرادیان L به‌روزرسانی کن",
    "پایان",
    "theta را برگردان"
  ]
}
```

# آزمایش‌ها {#experiments}

## تنظیمات {#setup}

مجموعه‌داده‌ها، معیارهای ارزیابی، خطوط پایه و جزئیات پیاده‌سازی را شرح دهید.

| تنظیم | مقدار |
|:-------|------:|
| بهینه‌ساز | Adam |
| نرخ یادگیری | ۰٫۰۰۱ |
| اندازهٔ دسته | ۶۴ |
: تنظیمات آموزش {#tbl-setup}

## نتایج اصلی {#results}

مقایسهٔ اصلی را در @tbl-results گزارش دهید.

| روش | معیار الف | معیار ب |
|:----|---------:|--------:|
| خط پایه | ۰٫۸۱ | ۰٫۷۴ |
| روش پیشنهادی | ۰٫۸۷ | ۰٫۸۰ |
: مقایسهٔ اصلی با روش‌های خط پایه {#tbl-results}

## مطالعهٔ حذف {#ablation}

هر مؤلفه را جداگانه حذف کنید و تغییر عملکرد را گزارش دهید.

# بحث و محدودیت‌ها {#discussion}

تفسیر نتایج، شرایط شکست روش و فرض‌های محدودکننده را بیان کنید.

# نتیجه‌گیری {#conclusion}

سهم اصلی، قوی‌ترین شاهد و گام پژوهشی بعدی را در یک پاراگراف کوتاه جمع‌بندی کنید.
"""
)

_LETTER = (
    _HEADER
    + """title: نامهٔ اداری
author: نام و نام خانوادگی
institution: نام سازمان
date: ۱۴۰۵/۰۹/۰۴
line_spacing: 1.4
page_numbers: false
---

به: مدیریت محترم واحد فناوری اطلاعات

**موضوع:** درخواست بررسی و تأیید مستندات

با سلام و احترام،

به پیوست مستندات مربوط به پروژهٔ جاری جهت بررسی و اعلام نظر ارسال می‌گردد. خواهشمند است دستور فرمایید نتیجهٔ بررسی حداکثر تا پایان هفتهٔ آینده اعلام شود.

پیشاپیش از همکاری شما سپاسگزارم.

با تجدید احترام

نام و نام خانوادگی

سمت — نام سازمان
"""
)

_CV = (
    _HEADER
    + """title: نام و نام خانوادگی
subject: مهندس نرم‌افزار
author: نام و نام خانوادگی
date: ۱۴۰۵
font_size: 11
line_spacing: 1.35
margin: 18,22,18,22
page_numbers: false
---

# خلاصهٔ حرفه‌ای {#summary}

مهندس نرم‌افزار با تجربه در طراحی و پیاده‌سازی سامانه‌های وب و پردازش داده؛ علاقه‌مند به مستندسازی، خودکارسازی و ابزارهای متن‌باز.

# اطلاعات تماس {#contact}

- رایانامه: name@example.com
- تلفن: ۰۹۱۲۰۰۰۰۰۰۰
- نشانی: تهران

# تحصیلات {#education}

| دوره | رشته | دانشگاه | سال |
|:------|:------|:---------|:----|
| کارشناسی ارشد | مهندسی کامپیوتر | دانشگاه نمونه | ۱۴۰۲ |
| کارشناسی | مهندسی نرم‌افزار | دانشگاه نمونه | ۱۴۰۰ |
: سوابق تحصیلی {#tbl-education}

# تجربه‌های شغلی {#experience}

1. توسعه‌دهندهٔ بک‌اند، شرکت نمونه (۱۴۰۲ تا کنون): طراحی API و بهبود کارایی پایگاه داده.
2. کارآموز تحلیل داده، آزمایشگاه نمونه (۱۴۰۱): گزارش‌سازی و مصورسازی داده‌ها.

# مهارت‌ها {#skills}

- زبان‌ها: Python، JavaScript، SQL
- ابزارها: Git، Docker، Linux
- مهارت‌های نرم: کار تیمی، مستندسازی، حل مسئله
"""
)

_REPORT = (
    _HEADER
    + """title: گزارش فنی پروژه
subject: تحلیل عملکرد و پیشنهادهای بهبود
author: تیم پروژه
institution: واحد مهندسی
date: ۱۴۰۵
cover: true
toc: true
heading_numbers: true
list_of_figures: true
list_of_tables: true
page_numbers: "صفحه {page} از {total}"
citation_style: numeric
refs: refs.bib
---

# خلاصهٔ مدیریتی {#summary}

هدف، یافته‌ها و پیشنهادهای اصلی این گزارش را در یک بند بیاورید.

# دامنه و روش {#scope}

روش گردآوری داده‌ها و محدودیت‌های تحلیل را توضیح دهید [@knuth1984].

# یافته‌ها {#findings}

| شاخص | هدف | نتیجه | وضعیت |
|:------|:----|:------|:------|
| سرعت | ۱۰۰ | ۱۱۲ | مطلوب |
| خطا | کمتر از ۲٪ | ۱٫۴٪ | مطلوب |
| رضایت | ۸۰٪ | ۷۶٪ | نیازمند بهبود |
: خلاصهٔ شاخص‌های کلیدی {#tbl-kpis}

![روند شاخص‌ها در دورهٔ آزمایش](assets/sample.png){width=120mm #fig-trend}

# تحلیل و بحث {#analysis}

یافته‌های @tbl-kpis را با هدف‌های تعیین‌شده مقایسه کنید و علت انحراف‌ها را بر پایهٔ [@proakis2008] و [@shannon1948] تحلیل کنید. مدل رشد را می‌توان به شکل @eq-growth نوشت:

$$ g(t) = g_0 (1 + r)^t $$ {#eq-growth}

# پیشنهادها {#recommendations}

1. بهبود فرایند پایش شاخص‌ها.
2. آموزش کاربران و به‌روزرسانی مستندات.
3. بازبینی دوره‌ای اهداف در پایان هر فصل.

# پیوست {#appendix}

جزئیات فنی و جدول‌های تکمیلی را این‌جا قرار دهید.
"""
)

_INVOICE = (
    _HEADER
    + """subject: فاکتور فروش کالا و خدمات
date: ۱۴۰۵/۰۹/۰۱
font_size: 11
line_spacing: 1.3
margin: 18,20,18,20
page_numbers: false
---

```invoice
{
  "kind": "invoice",
  "title": "فاکتور فروش",
  "number": "INV-1405-001",
  "date": "۱۴۰۵/۰۹/۰۱",
  "due_date": "۱۴۰۵/۰۹/۱۵",
  "order_no": "PO-1405-014",
  "seller": {"name": "شرکت نمونه", "address": "تهران، خیابان نمونه، پلاک ۱",
             "phone": "۰۲۱-۱۲۳۴۵۶۷۸", "economic_code": "۱۲۳۴۵۶۷۸۹۰",
             "registration": "۱۲۳۴۵"},
  "buyer": {"name": "نام مشتری", "address": "نشانی مشتری",
            "national_id": "۰۰۰۰۰۰۰۰۰۰"},
  "currency": "ریال",
  "tax_rate": 10,
  "payment_terms": "واریز به شمارهٔ حساب اعلام‌شده تا تاریخ سررسید",
  "items": [
    {"description": "طراحی رابط کاربری", "qty": 1, "unit": "پروژه", "unit_price": 120000000},
    {"description": "توسعهٔ سامانهٔ وب", "qty": 1, "unit": "پروژه", "unit_price": 250000000},
    {"description": "پشتیبانی شش‌ماهه", "qty": 6, "unit": "ماه", "unit_price": 10000000}
  ],
  "notes": ["گارانتی ۱۲ ماهه از تاریخ تحویل.", "شرایط مرجوعی طبق قرارداد است."]
}
```
"""
)

_PROFORMA = (
    _HEADER
    + """subject: پیش‌فاکتور کالا و تجهیزات صنعتی
date: ۱۴۰۵/۰۹/۰۱
font_size: 11
line_spacing: 1.3
margin: 18,20,18,20
page_numbers: false
---

```invoice
{
  "kind": "proforma",
  "title": "پیش‌فاکتور فروش",
  "number": "PI-1405-001",
  "date": "۱۴۰۵/۰۹/۰۱",
  "validity": "۳۰ روز از تاریخ صدور",
  "order_no": "INQ-1405-020",
  "seller": {"name": "شرکت نمونه", "address": "تهران، شهرک صنعتی",
             "phone": "۰۲۱-۱۲۳۴۵۶۷۸", "economic_code": "۱۲۳۴۵۶۷۸۹۰"},
  "buyer": {"name": "کارخانهٔ نمونه", "address": "اصفهان", "economic_code": "۹۸۷۶۵۴۳۲۱۰"},
  "currency": "ریال",
  "incoterms": "FOB بندرعباس (Incoterms 2020)",
  "delivery": "۳۰ روز کاری پس از پیش‌پرداخت",
  "payment_terms": "۵۰٪ پیش‌پرداخت، ۵۰٪ قبل از ارسال",
  "tax_rate": 10,
  "shipping": 50000000,
  "items": [
    {"description": "دستگاه CNC مدل X200", "code": "8458.10", "qty": 2,
     "unit": "دستگاه", "unit_price": 5000000000, "discount": "2%"},
    {"description": "نصب و راه‌اندازی", "code": "9987.20", "qty": 1,
     "unit": "سرویس", "unit_price": 500000000, "tax_rate": 0}
  ],
  "notes": ["قیمت‌ها بر اساس نرخ ارز روز صدور است."],
  "exclusions": ["مجوزهای واردات گمرکی"],
  "show_signatures": true
}
```
"""
)

_MEMO = (
    _HEADER
    + """title: یادداشت اداری
date: ۱۴۰۵/۰۹/۰۱
font_size: 11
line_spacing: 1.4
margin: 20,22,20,22
page_numbers: false
---

| عنوان | مقدار |
|:------|:------|
| به | مدیریت محترم واحد فناوری اطلاعات |
| از | واحد توسعهٔ نرم‌افزار |
| تاریخ | ۱۴۰۵/۰۹/۰۱ |
| موضوع | تغییر فرایند ثبت درخواست‌های پشتیبانی |
| رونوشت | واحد کیفیت |
: مشخصات یادداشت

از ابتدای هفتهٔ آینده، همهٔ درخواست‌های پشتیبانی از طریق سامانهٔ جدید ثبت می‌شوند و کانال‌های پیشین غیرفعال خواهند شد. این تغییر برای یکپارچگی سوابق و گزارش‌گیری لازم است.

**اقدام مورد انتظار:** لطفاً تا پایان هفتهٔ جاری فهرست کاربران هر واحد را تأیید و به واحد توسعه ارسال فرمایید.

| اقدام | مسئول | مهلت |
|:------|:------|:-----|
| اعلام کاربران سامانه | مدیریت واحدها | ۱۴۰۵/۰۹/۰۶ |
| آموزش کاربران کلیدی | واحد آموزش | ۱۴۰۵/۰۹/۱۰ |
| راه‌اندازی کامل | واحد توسعه | ۱۴۰۵/۰۹/۱۴ |
: اقدامات و مهلت‌ها

نام و امضای تهیه‌کننده: واحد توسعهٔ نرم‌افزار
"""
)

_PROPOSAL = (
    _HEADER
    + """title: عنوان پروپوزال
subject: پیشنهاد اجرای پروژه برای مشتری
author: تیم پیشنهاددهنده
institution: نام شرکت / سازمان
date: ۱۴۰۵
cover: true
toc: true
heading_numbers: true
page_numbers: "صفحه {page} از {total}"
font_size: 11
line_spacing: 1.4
margin: 20,22,20,22
---

# خلاصهٔ اجرایی {#summary}

مسئلهٔ مشتری، راه‌حل پیشنهادی، خروجی‌های کلیدی و مزیت اصلی را در یک بند کوتاه بیان کنید.

# بیان مسئله و هدف {#problem}

زمینهٔ کسب‌وکار، نیازها و معیارهای موفقیت پروژه را شرح دهید.

# دامنه و خروجی‌ها {#scope}

- ماژول اول: تحلیل و طراحی راه‌حل
- ماژول دوم: پیاده‌سازی و آزمون
- ماژول سوم: استقرار و تحویل مستندات

# آنچه خارج از دامنه است {#exclusions}

- زیرساخت سخت‌افزاری و شبکه
- پشتیبانی عملیاتی فراتر از دورهٔ تضمین

# زمان‌بندی {#timeline}

| مرحله | شرح | مدت (هفته) |
|:------|:----|------:|
| ۱ | تحلیل و طراحی | ۲ |
| ۲ | پیاده‌سازی و آزمون | ۴ |
| ۳ | استقرار و آموزش | ۱ |
: زمان‌بندی پیشنهادی

# قیمت و شرایط پرداخت {#pricing}

| شرح | مبلغ (ریال) |
|:----|------:|
| حق‌الزحمهٔ پیاده‌سازی | ۵۰۰٬۰۰۰٬۰۰۰ |
| آموزش و تحویل مستندات | ۸۰٬۰۰۰٬۰۰۰ |
| پشتیبانی سه‌ماهه | ۹۰٬۰۰۰٬۰۰۰ |
: برآورد هزینه‌ها

شرایط پرداخت: ۴۰٪ با امضای قرارداد، ۴۰٪ پس از تحویل نسخهٔ آزمایشی و ۲۰٪ پس از تحویل نهایی.

# فرضیات و وابستگی‌ها {#assumptions}

- دسترسی به کاربران کلیدی برای جلسات تحلیل فراهم می‌شود.
- زیرساخت استقرار از سوی مشتری تأمین می‌گردد.

# پذیرش و گام بعدی {#acceptance}

| پیشنهاددهنده | کارفرما |
|:--------------|:--------|
| نام و امضا: | نام و امضا: |
: صفحهٔ امضا
"""
)

_MINUTES = (
    _HEADER
    + """title: صورت‌جلسه
subject: جلسهٔ دوره‌ای پروژه
author: دبیر جلسه
date: ۱۴۰۵/۰۹/۰۱
font_size: 11
line_spacing: 1.4
margin: 20,22,20,22
page_numbers: false
---

| عنوان | مقدار |
|:------|:------|
| عنوان جلسه | بررسی پیشرفت پروژه |
| تاریخ و ساعت | ۱۴۰۵/۰۹/۰۱، ۱۰:۰۰ تا ۱۱:۳۰ |
| مکان / بستر | سالن کنفرانس / جلسهٔ برخط |
| دبیر جلسه | نام دبیر |
: مشخصات جلسه

# حاضران {#attendees}

| نام | سمت | حضور |
|:----|:----|:-----|
| نام اول | مدیر پروژه | حاضر |
| نام دوم | کارشناس فنی | حاضر |
| نام سوم | نمایندهٔ مشتری | عذرخواه |
: فهرست حاضران

# دستور جلسه {#agenda}

1. مرور مصوبات جلسهٔ قبل.
2. بررسی پیشرفت فاز جاری.
3. ریسک‌ها و مسائل باز.

# خلاصهٔ بحث {#discussion}

مهم‌ترین مباحث مطرح‌شده و دیدگاه‌ها را بدون نسبت‌دادن موارد خارج از صورت‌جلسه ثبت کنید.

# مصوبات و اقدامات {#actions}

| شماره | تصمیم / اقدام | مسئول | مهلت |
|:-----:|:---------------|:------|:-----|
| ۱ | تکمیل مستندات فاز اول | کارشناس فنی | ۱۴۰۵/۰۹/۰۸ |
| ۲ | تأیید خروجی‌ها توسط مشتری | نمایندهٔ مشتری | ۱۴۰۵/۰۹/۱۰ |
: مصوبات و اقدامات

جلسهٔ بعدی: ۱۴۰۵/۰۹/۱۵، ساعت ۱۰:۰۰.

امضای دبیر و رئیس جلسه: …
"""
)

_SOP = (
    _HEADER
    + """title: رویهٔ اجرایی استاندارد
subject: عنوان فرایند قابل تکرار
author: واحد کیفیت
date: ۱۴۰۵
cover: true
toc: true
heading_numbers: true
page_numbers: "صفحه {page} از {total}"
font_size: 11
line_spacing: 1.4
margin: 20,22,20,22
---

# هدف {#purpose}

هدف این رویه، تعریف روش استاندارد و قابل تکرار برای انجام فرایند و تضمین یکنواختی خروجی‌ها است.

# دامنه {#scope}

این رویه بر همهٔ واحدهایی که در این فرایند نقش دارند اعمال می‌شود و شامل فعالیت‌های پس از تحویل نمی‌شود.

# مسئولیت‌ها {#roles}

| نقش | مسئولیت |
|:----|:--------|
| مدیر فرایند | تأیید مراحل و منابع |
| مجری | اجرای گام‌ها و ثبت سوابق |
| واحد کیفیت | بازبینی و ممیزی دوره‌ای |
: مسئولیت‌ها

# تعاریف {#definitions}

- **سند مرجع:** مستند تأییدشده‌ای که ورودی اصلی فرایند است.
- **بازبینی:** کنترل صحت و کامل‌بودن خروجی پیش از تحویل.

# روش اجرا {#procedure}

1. دریافت و ثبت درخواست در سامانه.
2. بررسی کامل‌بودن مدارک و اعلام نقص‌ها به درخواست‌کننده.
3. اجرای مراحل فنی مطابق دستورالعمل پیوست.
4. ثبت نتایج و بازبینی توسط واحد کیفیت.
5. تحویل خروجی و بایگانی سوابق.

> [!WARNING]
> پیش از تأیید خروجی، نسخه‌پشتیبان داده‌ها تهیه شود و هیچ تغییری بدون ثبت در سامانه اعمال نشود.

# تاریخچهٔ ویرایش {#revisions}

| نسخه | تاریخ | شرح تغییر | تهیه‌کننده |
|:----:|:------|:----------|:-----------|
| ۱٫۰ | ۱۴۰۵/۰۹/۰۱ | انتشار اولیه | واحد کیفیت |
| ۱٫۱ | ۱۴۰۵/۱۰/۰۱ | به‌روزرسانی گام ۴ | واحد کیفیت |
: تاریخچهٔ ویرایش‌ها
"""
)

_REPORT_EXTRA = ""


def _sample_chart() -> bytes:
    """A small clean line chart used as the starter figure."""
    width, height = 1200, 640
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    left, right, top, bottom = 110, width - 50, 50, height - 80
    # Grid
    for step in range(6):
        y = top + (bottom - top) * step / 5
        draw.line((left, y, right, y), fill=(226, 232, 240), width=2)
    for step in range(7):
        x = left + (right - left) * step / 6
        draw.line((x, top, x, bottom), fill=(226, 232, 240), width=2)
    draw.line((left, top, left, bottom), fill=(51, 65, 85), width=4)
    draw.line((left, bottom, right, bottom), fill=(51, 65, 85), width=4)

    def curve(fn, color):
        points = []
        for step in range(121):
            t = step / 120
            x = left + (right - left) * t
            y = bottom - (bottom - top) * fn(t)
            points.append((x, y))
        draw.line(points, fill=color, width=7, joint="curve")
        for index in range(0, len(points), 12):
            px, py = points[index]
            draw.ellipse((px - 6, py - 6, px + 6, py + 6), fill=color)

    curve(lambda t: 0.15 + 0.7 * (1 - math.exp(-2.4 * t)), (37, 99, 235))
    curve(lambda t: 0.1 + 0.45 * (1 - math.exp(-1.6 * t)) + 0.04 * math.sin(9 * t),
          (220, 38, 38))
    # Simple legend keys (labels are in the Markdown caption)
    draw.rectangle((left + 28, top + 24, left + 70, top + 32), fill=(37, 99, 235))
    draw.rectangle((left + 28, top + 52, left + 70, top + 60), fill=(220, 38, 38))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


TEMPLATES: dict[str, dict] = {
    "thesis": {
        "description": "Persian thesis with cover metadata, TOC, numbered headings, "
                       "lists of figures/tables, citations and bibliography",
        "file": "thesis.md",
        "markdown": _THESIS,
        "refs": True,
        "image": True,
    },
    "article": {
        "description": "Journal article with abstract, keywords, equation, table, "
                       "citations and bibliography",
        "file": "article.md",
        "markdown": _ARTICLE,
        "refs": True,
        "image": False,
    },
    "ml-paper": {
        "description": "Modern machine-learning paper: abstract, contributions, "
                       "method, algorithm, experiments, ablations, limitations and "
                       "reproducibility statements",
        "file": "paper.md",
        "markdown": _ML_PAPER,
        "refs": True,
        "image": False,
    },
    "ml-paper-fa": {
        "description": "Persian RTL modern machine-learning paper with abstract, "
                       "contributions, method, algorithm, experiments, ablations "
                       "and reproducibility statements",
        "file": "paper-fa.md",
        "markdown": _ML_PAPER_FA,
        "refs": True,
        "image": False,
    },
    "letter": {
        "description": "Formal Persian letter with addressee, subject and signature",
        "file": "letter.md",
        "markdown": _LETTER,
        "refs": False,
        "image": False,
    },
    "cv": {
        "description": "Persian résumé with summary, contact, education table, "
                       "experience and skills",
        "file": "cv.md",
        "markdown": _CV,
        "refs": False,
        "image": False,
    },
    "report": {
        "description": "Technical report with summary, KPIs table, figure, "
                       "recommendations and citations",
        "file": "report.md",
        "markdown": _REPORT,
        "refs": True,
        "image": True,
    },
    "invoice": {
        "description": "Computed Persian invoice: items, discount, VAT, total and amount in words",
        "file": "invoice.md",
        "markdown": _INVOICE,
        "refs": False,
        "image": False,
    },
    "proforma": {
        "description": "Industrial proforma invoice: validity, Incoterms, payment terms, "
                       "exclusions, signatures and computed totals",
        "file": "proforma.md",
        "markdown": _PROFORMA,
        "refs": False,
        "image": False,
    },
    "memo": {
        "description": "Business memo with To/From/Subject fields and action table",
        "file": "memo.md",
        "markdown": _MEMO,
        "refs": False,
        "image": False,
    },
    "proposal": {
        "description": "Project proposal: cover, executive summary, scope, timeline, "
                       "pricing and signature page",
        "file": "proposal.md",
        "markdown": _PROPOSAL,
        "refs": False,
        "image": False,
    },
    "minutes": {
        "description": "Meeting minutes: info, attendees, agenda, decisions/actions "
                       "with owners and deadlines",
        "file": "minutes.md",
        "markdown": _MINUTES,
        "refs": False,
        "image": False,
    },
    "sop": {
        "description": "Standard operating procedure: purpose, scope, roles, steps, "
                       "safety callout and revision history",
        "file": "sop.md",
        "markdown": _SOP,
        "refs": False,
        "image": False,
    },
}


def list_templates() -> dict:
    names = sorted(TEMPLATES)
    return {
        "templates": [
            {"name": name, "description": TEMPLATES[name]["description"],
             "files": [TEMPLATES[name]["file"]]
             + (["refs.bib"] if TEMPLATES[name]["refs"] else [])
             + (["assets/sample.png"] if TEMPLATES[name]["image"] else [])}
            for name in names
        ],
        "hint": "virasta new TEMPLATE -o my-project",
    }


def create_project(template: str, out_dir, *, force: bool = False) -> dict:
    """Write the files of *template* into *out_dir*."""
    name = (template or "").strip().lower()
    if name not in TEMPLATES:
        raise ValueError(f"unknown template {template!r}; available: "
                         + ", ".join(sorted(TEMPLATES)))
    spec = TEMPLATES[name]
    root = Path(out_dir)
    if root.exists() and not root.is_dir():
        raise ValueError(f"{root} exists and is not a directory; choose another -o path")
    planned: list[tuple[Path, bytes]] = [
        (root / spec["file"], spec["markdown"].encode("utf-8")),
    ]
    if spec["refs"]:
        planned.append((root / "refs.bib", _REFS_BIB.encode("utf-8")))
    if spec["image"]:
        planned.append((root / "assets" / "sample.png", _sample_chart()))

    existing = [str(path) for path, _ in planned if path.exists()]
    if existing and not force:
        raise ValueError(
            "these files already exist and would be overwritten: "
            + ", ".join(existing)
            + "; pass --force to overwrite them, or choose another -o folder")

    root.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for path, data in planned:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        written.append(str(path))
    main = root / spec["file"]
    target_pdf = main.with_suffix(".pdf")
    return {
        "template": name,
        "dir": str(root),
        "files": written,
        "next": f'virasta build "{main}" -o "{target_pdf}"',
    }
