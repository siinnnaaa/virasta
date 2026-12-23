---
title: A Compact Report Template for Digital Communications
author: Sina Effati
subject: IEEE-style manuscript
style: ieee
refs: refs.bib
---

# Introduction {#intro}

Digital modulation is a fundamental building block of modern communication
systems [@proakis2008].  The channel capacity limit introduced by Shannon
[@shannon1948] and transmit-diversity techniques [@alamouti1998] set the
benchmarks for the experiments described here.

# System Model {#model}

The received signal-to-noise ratio at the detector is given by:

$$ \mathrm{SNR} = \frac{P_t}{N_0 B} $$ {#eq-snr}

Figure @fig-ber shows the bit-error-rate curve, and Table @tbl-results
summarises the measured values.

![Measured bit error rate versus Eb/N0](assets/sample.png){width=110mm #fig-ber}

| Modulation | 5 dB | 8 dB | 10 dB |
|:-----------|-----:|-----:|------:|
| BPSK | 0.006 | 0.0002 | 0.00001 |
| QPSK | 0.012 | 0.0005 | 0.00003 |
: Measured BER for the three schemes {#tbl-results}

# Results and Conclusion {#results}

The measurements agree with the theoretical expression @eq-snr and with the
baseline results in [@proakis2008].  Full-fidelity Persian reports use
`style: persian-journal` or `style: thesis` on the same Markdown source.
