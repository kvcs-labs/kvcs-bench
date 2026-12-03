# Muon anomaly: primary-source manifest

Reference material for independent review. Equation numbers belong to the indicated
edition; PDF pages and extraction line numbers are one-based. Dates are publication
or arXiv submission dates, not download dates.

| ID  | Author and version                                                                                                | Location                                                                                                                  |
| --- | ----------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| A   | Hayakawa and Kinoshita, [hep-ph/9708227v3][av], 1997-10-23; [journal DOI 10.1103/PhysRevD.57.465][aj], 1998-01-01 | [v3 PDF][a], p. 22, Sec. V, Eq. (5.5)                                                                                     |
| B   | Mohr and Taylor, CODATA 1998 adjustment, [RMP DOI 10.1103/RevModPhys.72.351][bj], 2000-04-01                      | [NIST copy of RMP edition][b], printed p. 479 (PDF p. 129), Appendix C, Eqs. (C25), (C26), (C27) and their adjoining text |
| C   | Hayakawa and Kinoshita, [hep-ph/0112102v1][cv], 2001-12-06; arXiv DOI `10.48550/arXiv.hep-ph/0112102`             | [v1 PDF][c], p. 6, Eq. (9)                                                                                                |
| D   | Hayakawa and Kinoshita, [journal erratum DOI 10.1103/PhysRevD.66.019902][dj], 2002-07-30                          | [APS PDF][d], only page, Eq. (4); context in Eqs. (1)-(3)                                                                 |

## Reproducible locators

SHA-256 of the PDF bytes served by each linked PDF endpoint:

```text
A 5576e98cbdaca609e22515800f8e4a062fbb05410fd79b0bf6bc84b58941c6e2
B 85b46e0dd87367fdea362e01b3591329407d4085f1fe7528f9d5e612b71d4933
C 06910a8cbc6da553a5b19eaf35332851dbd1be9ac3615d1fd2c05613fca683a6
D 2ac5e35080347ab2d2fe37f62a80d60ce8aa6f5aa478d5ba1d59ee8d868a8089
```

For the extraction hashes below, stream the matching PDF to Poppler `pdftotext`
26.11.0. Set `p`, `lo`, and `hi` from the row. Hash the selected UTF-8 bytes,
including the final LF, without normalizing whitespace or Unicode.

```sh
pdftotext -f "$p" -l "$p" -raw -enc UTF-8 -eol unix -nopgbrk - - |
  sed -n "${lo},${hi}p" | sha256sum
```

| ID  | PDF page | Lines (inclusive) | Span SHA-256                                                       |
| --- | -------: | ----------------- | ------------------------------------------------------------------ |
| A   |       22 | 24-27             | `507ef089feee8bc0954bda4f7d8d5aea794eab3f18c7cbf9940f10db514a1b3f` |
| B   |      129 | 4-11              | `c5920b9b28f4340b794840a635beb3d6d676b3e392ca7699193a0518e37accfd` |
| B   |      129 | 21-28             | `6010d86c65f3089ecbb59b934882c8779541da45bcea5dd0fbf961fd0881c5ac` |
| B   |      129 | 46-49             | `60457a6fcaa5acd0fb1088d6b9b81ce9917b116decb85bae994cf6e48a276413` |
| C   |        6 | 1-4               | `f03791992ce71635cb5e48b9f6d08a6400622e889cbcf51d6dfbcf8ee949a6f0` |
| D   |        1 | 24-26             | `d579c6240211ceb700fe7670b4c55721818f309d257cc5a3dbca2352c8519e28` |

[av]: https://arxiv.org/abs/hep-ph/9708227v3
[aj]: https://doi.org/10.1103/PhysRevD.57.465
[a]: https://arxiv.org/pdf/hep-ph/9708227v3
[bj]: https://doi.org/10.1103/RevModPhys.72.351
[b]: https://pml.nist.gov/cuu/pdf/CODATA_RMP2000.pdf
[cv]: https://arxiv.org/abs/hep-ph/0112102v1
[c]: https://arxiv.org/pdf/hep-ph/0112102v1
[dj]: https://doi.org/10.1103/PhysRevD.66.019902
[d]: https://journals.aps.org/prd/pdf/10.1103/PhysRevD.66.019902
