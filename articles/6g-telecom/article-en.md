---
title: "Architecture, Enabling Technologies, and Challenges of Sixth-Generation (6G) Wireless Networks: An Analytical Review"
subject: "Review Article — Telecommunications and Wireless Networks"
author: "Sina Rezaei; Maryam Ahmadi"
rtl: false
style: journal
cover: true
lang: en-US
date: 2026
margin: 18
page_numbers: "{page}"
header: "Journal of Telecommunications Engineering — 6G Special Issue"
font: "Times New Roman"
latin_font: "Times New Roman"
figure_label: "Fig. {n}"
table_label: "Table {n}"
equation_label: "Eq. ({n})"
references_title: "References"
authors: [{"name": "Sina Rezaei", "affiliation": "School of Electrical and Computer Engineering, University of Tehran", "email": "s.rezaei@example.com", "orcid": "0000-0002-1825-0097", "corresponding": true}, {"name": "Maryam Ahmadi", "affiliation": "Telecommunications Research Institute, Sharif University of Technology"}]
affiliations: ["School of Electrical and Computer Engineering, University of Tehran", "Telecommunications Research Institute, Sharif University of Technology"]
abstract: "The sixth generation of wireless networks (6G) is expected to provide an integrated framework for communication, sensing, computation, and artificial intelligence by the end of the current decade, overcoming the capacity, latency, and coverage limits of 5G. This paper presents an analytical review of the 6G vision, quantitative IMT-2030 requirements, enabling technologies, a reference architecture, and open research challenges. We first review emerging applications such as holographic extended reality, digital twins, full autonomy, and industrial robotics, together with the IMT-2030 targets including a 1 Tbps peak data rate, sub-0.1 ms air latency, a connection density of 10<sup>7</sup> devices/km², and seven-nines reliability. We then analyze five key technology families: terahertz and optical wireless spectrum, reconfigurable intelligent surfaces and massive MIMO, native network artificial intelligence, integrated sensing and communication with semantic communications, and non-terrestrial networks based on low-Earth-orbit satellites. A layered reference architecture for the convergence of these technologies is proposed, and challenges in channel modeling, energy efficiency, security, privacy, and standardization are discussed. Our main finding is that 6G is not merely an increase in data rate but a transition toward an intelligent, sensing, sustainable, and human-centric network whose realization requires simultaneous advances in hardware, algorithms, standards, and business models."
keywords: "6G; terahertz communications; reconfigurable intelligent surfaces; integrated sensing and communication; network artificial intelligence; non-terrestrial networks; semantic communications"
csl: ieee.csl
refs: refs.bib
funding: "This work was supported by research project grant 1405-6G-021."
competing_interests: "The authors declare that they have no competing interests in this research."
data_availability: "The chart and table values in this review are illustrative and are presented within the article."
author_contributions: "Sina Rezaei: structure design, review of enabling technologies, and initial drafting; Maryam Ahmadi: architecture analysis, review of challenges, and final editing."
ai_statement: "AI tools were used for language editing and formatting of this version; the authors are responsible for the scientific content."
---

# Introduction {#intro}

Wireless communications over the past three decades have followed a continuous path from the second to the fifth generation, increasing capacity, reducing latency, and extending coverage. With the commercialization of 5G and the gradual deployment of its advanced version, the attention of the research community and standardization bodies has turned to the sixth generation (6G), which is expected to begin commercial operation around 2030 and to shape the communication infrastructure of the next decade [@saad2020; @itu2030]. Unlike earlier generations, which were measured mainly by data rate and coverage, 6G is defined by a set of multidimensional requirements: very high capacity, ultra-low latency, extreme reliability, support for massive numbers of devices, accurate environmental sensing, and convergence with artificial intelligence [@zhang2019; @you2021].

Although 5G provides a suitable infrastructure for mobile broadband, the Internet of Things, and low-latency communications, its limitations in simultaneously delivering data rates of several hundred gigabits per second, ubiquitous three-dimensional coverage, environmental sensing, and energy efficiency are the main motivation for moving toward 6G [@giordani2020; @zhang2019]. Emerging applications such as holographic extended reality, digital twins of cities, full autonomy in complex environments, collaborative industrial robotics, and direct satellite-to-device communications create different traffic patterns and quality requirements that current architectures cannot easily address [@letaief2019; @saad2020].

This paper presents an analytical review of the state of 6G. We first review the vision, emerging applications, and quantitative requirements of IMT-2030. We then analyze enabling technologies in five main categories: terahertz spectrum, reconfigurable intelligent surfaces and massive MIMO, native network artificial intelligence, integrated sensing and communication and semantic communications, and non-terrestrial networks. Next, we propose a layered reference architecture for the convergence of these technologies and discuss challenges in channel modeling, energy efficiency, security, and standardization. The goal is to provide newcomers and network engineers with a structured picture of where each technology stands and how they depend on one another.

# Vision, Applications, and Requirements {#vision}

## Emerging Applications {#use-cases}

The 6G vision encompasses a set of application scenarios that go beyond human-to-human and human-to-machine communication [@saad2020; @itu2030]. In holographic and multi-sensory extended reality, images, touch, and even smell are transmitted simultaneously, demanding very stringent data rates and latency [@giordani2020]. In a digital twin, a live model of a factory or city must be fed by sensor, camera, and control-system data, with decisions made at the network edge. Full level-5 autonomy and collaborative robotics also require extreme reliability, precise positioning, and continuous environmental sensing [@zhang2019]. Finally, direct satellite-to-device internet enables coverage of remote areas, seas, and aircraft, turning three-dimensional coverage from an idea into an operational requirement [@giordani2021ntn].

## Quantitative Requirements and the Gap to 5G {#requirements}

ITU-R has published the framework and objectives of IMT-2030 in Recommendation M.2160, which forms the backbone of 6G requirements [@itu2030]. @tbl-kpis summarizes these targets in comparison with 5G. A peak data rate of 1 Tbps, a user-experienced data rate of 10 Gbps, air latency below 0.1 ms, and seven-nines reliability are among the most important indicators [@zhang2019; @you2021].

| Metric | 5G (IMT-2020) | 6G (IMT-2030) | Key technology or mechanism |
|:---|:---|:---|:---|
| Peak data rate | 20 Gbps | 1 Tbps | Terahertz spectrum and massive MIMO |
| User-experienced data rate | 100 Mbps | 10 Gbps | Precise beamforming and RIS |
| Air latency | 1 ms | 0.1 ms | Edge computing and software-defined networking |
| Connection density | 10<sup>6</sup> devices/km² | 10<sup>7</sup> devices/km² | Massive machine-type and sensor communications |
| Reliability | 99.999% | 99.99999% | Strong coding and multi-path diversity |
| Energy efficiency | 100× relative to 4G | Significant and sustainable improvement | Deep sleep and energy harvesting |
| Positioning accuracy | Meter to centimeter | Centimeter to millimeter | Integrated sensing and wide bandwidth |
: Comparison of key 5G and 6G indicators based on the IMT-2030 framework {#tbl-kpis}

To understand the fundamental limit on data rate, consider the capacity of the Gaussian relay channel. According to @eq-capacity, the linear capacity increases with bandwidth and with the logarithm of the signal-to-noise ratio [@rappaport2019]:

$$ C = B \log_2 \left( 1 + \frac{P \left| h \right|^2}{N_0 B} \right) $$ {#eq-capacity}

Increasing bandwidth is possible by moving to millimeter-wave and terahertz bands, but path loss and molecular absorption in these bands quickly become the main design problem [@akyildiz2022thz]. On the other hand, increasing the signal-to-noise ratio with very large arrays and reconfigurable intelligent surfaces raises hardware cost and processing complexity; therefore, joint optimization of spectrum, energy, and architecture is essential. @fig-throughput shows a schematic view of the target peak data-rate trend from 5G through 6G and its advanced version.

```chart
{
  "chart": "line",
  "title": "Target Peak Data Rate Growth",
  "labels": ["5G", "5G-Advanced", "6G"],
  "series": [{"name": "Peak data rate (Gbps)", "values": [20, 100, 1000]}],
  "y_label": "Gbps",
  "caption": "Target peak data rate growth from 5G to 6G (schematic values based on review reports)",
  "alt": "Line chart of target peak data rate growth from twenty to one thousand gigabits per second",
  "label": "fig-throughput"
}
```

# Enabling Technologies {#enablers}

## Terahertz Spectrum and Optical Wireless Communications {#thz}

The terahertz band, from roughly 100 GHz to 10 THz, provides bandwidth on the order of tens to hundreds of gigahertz and is the main candidate for delivering terabit-per-second data rates [@rappaport2019; @akyildiz2022thz]. However, three fundamental limitations exist. First, free-space path loss increases with the square of frequency, and above 300 GHz penetration and diffraction become very limited. Second, molecular absorption by water vapor and oxygen creates narrow, varying spectral windows that complicate channel and modulation design [@akyildiz2022thz]. Third, power generation and the implementation of analog-to-digital converters with multi-gigahertz bandwidth and low phase noise remain expensive [@rappaport2019].

To overcome path loss, very large phased arrays, narrow beamforming, and cooperation among multiple stations are used. Optical wireless communication and its combination with fiber-optic networks are also proposed as complements to radio bands. In practice, a 6G architecture will likely have a multi-layer spectrum approach that combines sub-7 GHz bands for coverage, millimeter-wave bands for capacity, and terahertz bands for short-range, very high-rate links [@you2021].

## Reconfigurable Intelligent Surfaces and Massive MIMO {#ris}

A reconfigurable intelligent surface (RIS) is a planar array of nearly passive elements that reflect an incident signal coherently by tuning phase or amplitude, reconstructing a line-of-sight path where the direct path is blocked [@basar2019; @wu2019ris]. A simple model of the received signal in an RIS system is given in @eq-ris.

$$ y = \left( \sum_{n=1}^{N} e^{j \theta_n} \right) x + w $$ {#eq-ris}

Here $x$ is the transmitted signal, $w$ is noise, $N$ is the number of surface elements, and $\theta_n$ is the tunable phase of element $n$. If the phases are chosen so that all terms add coherently, the array gain reaches the order of $N^2$, a feature that distinguishes RIS from conventional amplifiers [@wu2019ris]. The main challenges include channel estimation with a large number of elements, continuous versus discrete phase implementation, synchronization with mobile users, and interaction among multiple RISs in the network [@basar2019]. Massive MIMO and holographic surfaces also increase spatial gain and spatial resolution by packing more antennas into compact dimensions [@you2021].

## Native Network Artificial Intelligence {#ai}

Unlike earlier generations in which machine learning was used as an add-on for optimization after network design, in 6G artificial intelligence permeates all layers from the edge to the core [@letaief2019]. Its applications include channel estimation and prediction, beam management in massive arrays, dynamic spectrum and power allocation, packet scheduling, mobility management, anomaly detection, and security [@saad2020]. In distributed architectures, federated learning enables joint model training without transferring raw user data and is attractive for privacy and for reducing core-network load [@nguyen2021fl].

However, relying on data-driven models creates new challenges: generalization in changing environments, interpretability of decisions, runtime guarantees of latency and reliability, energy consumption of training and inference, and vulnerability to adversarial attacks [@letaief2019; @nguyen2021fl]. A 6G architecture must therefore enable the deployment of lightweight, robust edge models together with monitoring and auditable mechanisms.

## Integrated Sensing and Communication and Semantic Communications {#isac}

In 6G, the network no longer merely transports bits; it also senses the environment. In integrated sensing and communication (ISAC), a shared waveform is used both to transmit data and to extract information from environmental reflections, allowing the network to detect presence, position, velocity, and even the state of objects [@liu2020isac]. The main advantage is the sharing of spectrum, antennas, and hardware between radar and communication; however, a fundamental trade-off exists between sensing resolution and communication data rate that depends on waveform design, precoding, and optimization criteria [@liu2020isac]. Potential applications range from autonomous driving and traffic management to infrastructure monitoring and smart healthcare [@saad2020].

At another layer, semantic and task-oriented communication conveys information that is meaningful and relevant to the application goal rather than transmitting bits exactly [@gunduz2023]. By extracting features and shared models between transmitter and receiver, bandwidth consumption can be reduced, especially in Internet of Things and intelligent video applications. Nevertheless, defining perceptual quality metrics, semantic security, interoperability among different vendors, and performance evaluation against classical methods remain active research topics [@gunduz2023].

## Non-Terrestrial Networks and Low-Earth-Orbit Satellites {#ntn}

Ubiquitous coverage without gaps is one of the main promises of 6G. Non-terrestrial networks (NTN) include low-Earth-orbit (LEO) satellite constellations, aerial stations, and high-altitude platforms that integrate with the terrestrial network [@giordani2021ntn]. LEO satellites at altitudes of a few hundred kilometers provide propagation delays of a few milliseconds and high data rates, making them suitable for remote areas, seas, aviation, and disaster response [@giordani2021ntn]. Nevertheless, rapid satellite motion, handover between satellites and ground stations, channel variability, satellite power constraints, and spectral coexistence with terrestrial networks are major challenges [@giordani2021ntn; @saad2020]. In 6G, satellites can serve as space base stations, edge-computing nodes, and even sensing nodes, turning the network into a three-dimensional system [@giordani2021ntn].

# Reference Architecture and Performance Evaluation {#architecture}

Based on the technologies reviewed, a layered reference architecture for 6G can be envisioned. At the physical layer, massive arrays and reconfigurable intelligent surfaces operate in millimeter-wave and terahertz bands while also enabling environmental sensing. At the access layer, multi-mode base stations support terrestrial, aerial, and satellite users and use machine-learning-based beam control [@you2021; @letaief2019]. The edge layer includes edge computing, content caching, and inference of artificial intelligence models to reduce latency and core traffic [@saad2020].

At the control and coordination layer, software-defined controllers and RIS orchestrators are responsible for allocating spectrum, power, phase, and routes; this coordination must be performed with distributed computation and on very short timescales [@wu2019ris]. At a higher layer, a digital twin of the network and environment models and predicts the current state and helps optimize rate, energy, reliability, and security in a multi-objective manner. In this architecture, artificial intelligence is present as a cross-cutting layer at all levels rather than as a separate add-on [@letaief2019].

Performance evaluation of 6G is multi-objective and cannot be based on data rate alone. In addition to the indicators in @tbl-kpis, energy cost per bit, end-to-end latency including edge processing, reliability under mobility, sensing accuracy, and security must be considered. @fig-throughput shows only the overall trend of target peak data-rate growth, and its realization in practice depends on the combination of spectrum, station density, RIS, and artificial intelligence [@zhang2019; @you2021]. From a system-design perspective, evaluation should be based on realistic scenarios and mixed traffic so that alignment between architecture and application is guaranteed [@giordani2020].

# Challenges, Research Directions, and Security Considerations {#challenges}

## Channel Modeling and Hardware {#channel}

Channel modeling in 6G is far more complex than in earlier generations because of the combination of very high frequencies, large arrays in the near-field region, reconfigurable intelligent surfaces, and three-dimensional mobility [@akyildiz2022thz; @rappaport2019]. At terahertz frequencies, the instantaneous bandwidth is so large that narrowband models do not accurately describe path characteristics, and multipath scattering with very small delays must be modeled [@akyildiz2022thz]. For RIS, continuous versus discrete phase models and mutual coupling between elements make the design of optimization and channel-estimation algorithms difficult [@basar2019; @wu2019ris]. On the hardware side, amplifier linearity, oscillator phase noise, and the complexity of high-rate converters require new digital compensation methods and architectures [@rappaport2019].

## Energy Efficiency and Sustainability {#energy}

One of the main criticisms of earlier generations is the rapid growth of network energy consumption compared with relatively slow revenue growth. In 6G this tension intensifies because massive arrays, artificial intelligence processing, satellites, and sensing systems are all power-hungry [@saad2020; @you2021]. Therefore, "green 6G" has become a top priority. Solutions include deep sleep and intelligent wake-up, ambient energy harvesting, network design based on actual load, low-precision computing and lightweight models, and the use of RIS to reduce transmit power [@basar2019; @wu2019ris]. However, a comprehensive energy assessment must also consider the full lifecycle of manufacturing, deployment, and recycling of equipment rather than operational power alone [@saad2020].

## Security, Privacy, and Data Governance {#security}

The expansion of the attack surface in 6G stems from the massive number of devices, distributed artificial intelligence, satellite links, and reconfigurable intelligent surfaces. Physical-layer security can use channel characteristics for key generation and secret transmission, but the presence of RIS and controllable channels makes security analysis more complex [@basar2019]. In federated learning, although raw data is not transferred, inference attacks, model poisoning, and information leakage from gradients remain serious threats [@nguyen2021fl]. Semantic communication also creates new boundaries for protecting meaning and context that classical encryption does not fully cover [@gunduz2023]. A 6G security architecture must therefore be layered, auditable, and resilient to adversarial models, and must consider privacy from the design stage.

## Standardization and Deployment {#standard}

Realizing 6G requires global agreement on spectrum, radio interfaces, core architecture, and conformance evaluation. ITU-R has defined the IMT-2030 framework in Recommendation M.2160, and the process of studying and evaluating technologies continues in subsequent years [@itu2030]. At the same time, standardization bodies such as 3GPP are designing the evolution path from 5G-Advanced toward 6G [@giordani2020]. Practical challenges include infrastructure investment cost, coexistence with existing networks, terahertz spectrum management, supply-chain security, and guaranteeing interoperability among multi-vendor equipment [@saad2020; @giordani2020]. Without clear business models and open standards, enabling technologies will not easily become commercial products [@giordani2020].

# Conclusion {#conclusion}

6G is not only the next generation of wireless communications but also a convergence point for communication, sensing, computation, and artificial intelligence. This paper showed that IMT-2030 requirements go beyond terabit-per-second data rates and sub-0.1 ms latency to include sustainability, security, global coverage, and intelligence [@itu2030; @you2021]. Terahertz and optical wireless technologies, RIS and massive MIMO, native artificial intelligence, ISAC and semantic communications, and non-terrestrial networks are the main pillars for realizing this vision [@rappaport2019; @basar2019; @letaief2019; @liu2020isac; @gunduz2023; @giordani2021ntn].

However, the gap between vision and deployment remains large. Channel and hardware modeling at very high frequencies, energy efficiency, security and privacy in intelligent distributed systems, and coordination of standards and spectrum are the main open problems [@akyildiz2022thz; @nguyen2021fl; @saad2020]. Future research should move toward multi-objective evaluation with real data, lightweight and open architectures, shared field trials, and auditable security frameworks. Only then can 6G fulfill its promise of an inclusive, sustainable, and human-centric network [@zhang2019; @giordani2020].
