"""
The datasource registry: one entry per marketplace or other external
source (the CSGO-API skin catalog), read by the ETLs, the job definitions
and the ``datasource`` table seed.

Adding a marketplace starts here (see docs/development.md, Adding a data
source or feed). Its feeds are the ``JOB_DEFINITIONS`` whose ETL class
names it.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class DatasourceInfo:
    """
    One marketplace or other external source.

    Attributes:
        datasource_id: The ``datasource.datasource_id`` key ('1', '2', ...),
            stamped on every silver row. Never reuse or change one.
        slug: Lowercase snake_case name: the bronze S3 folder, the
            ``etl/<slug>/`` and ``connectors/<slug>/`` packages, and the
            prefix of its job names (``<slug>_<feed>``).
        name: Display name.
        url: The marketplace's homepage.
    """

    datasource_id: str
    slug: str
    name: str
    url: str


CSFLOAT = DatasourceInfo(datasource_id='1', slug='csfloat', name='CSFloat', url='https://csfloat.com')
SKINPORT = DatasourceInfo(datasource_id='2', slug='skinport', name='Skinport', url='https://skinport.com')
MARKET_CSGO = DatasourceInfo(
    datasource_id='3', slug='market_csgo', name='market.csgo.com', url='https://market.csgo.com'
)

# Not a marketplace: the game's skin catalog (def_index, paint_index,
# Doppler phases) as published by the community CSGO-API project.
CSGO_API = DatasourceInfo(
    datasource_id='4', slug='csgo_api', name='CSGO-API', url='https://github.com/ByMykel/CSGO-API'
)

DATASOURCES: dict[str, DatasourceInfo] = {
    ds.slug: ds for ds in (CSFLOAT, SKINPORT, MARKET_CSGO, CSGO_API)
}
