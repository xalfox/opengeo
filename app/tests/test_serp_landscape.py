from __future__ import annotations

from aeo.serp_aio import parse_serp_landscape


def test_parse_serp_landscape_paid_organic_paa_related():
    api_response = {
        "tasks": [
            {
                "result": [
                    {
                        "items": [
                            {
                                "type": "paid",
                                "domain": "ads.example.com",
                                "title": "Contrata freelancers",
                                "description": "Plataforma X",
                                "url": "https://ads.example.com/x",
                                "rank_absolute": 1,
                            },
                            {
                                "type": "organic",
                                "domain": "organic.example.com",
                                "title": "Guía react",
                                "url": "https://organic.example.com/r",
                                "rank_absolute": 3,
                            },
                            {
                                "type": "people_also_ask",
                                "items": [
                                    {"title": "¿Cuánto cobra un developer react?"},
                                    {"question": "mejor plataforma freelance"},
                                ],
                            },
                            {
                                "type": "related_searches",
                                "items": [
                                    {"title": "react freelance españa"},
                                    {"query": "contratar frontend"},
                                ],
                            },
                            {
                                "type": "ai_overview",
                                "references": [
                                    {
                                        "domain": "cite.example.com",
                                        "url": "https://cite.example.com/a",
                                        "title": "Cita",
                                    }
                                ],
                            },
                        ]
                    }
                ]
            }
        ]
    }
    landscape = parse_serp_landscape(api_response, keyword="react freelance")
    assert landscape["keyword"] == "react freelance"
    assert landscape["aio_present"] is True
    assert landscape["paid"][0]["domain"] == "ads.example.com"
    assert landscape["organic"][0]["domain"] == "organic.example.com"
    assert "¿Cuánto cobra un developer react?" in landscape["paa"]
    assert "react freelance españa" in landscape["related_searches"]
    assert "cite.example.com" in landscape["competitor_domains"]
    assert "ads.example.com" in landscape["competitor_domains"]
