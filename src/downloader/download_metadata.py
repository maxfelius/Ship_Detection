""" """

import logging

from .tool_requests import Session

logger = logging.getLogger(__name__)


class metadata:
    BASE_URL = "https://catalogue.dataspace.copernicus.eu/odata/v1/Bursts"
    VALID_POLARIZATION_CHANNELS = ("VV", "VH")

    start_date = None
    end_date = None
    PolarizationChannels = None
    area = None
    top = None  # integer
    skip = None  # integer

    def __init__(self, **kwargs):
        self.session = Session()
        self.set_data(**kwargs)

    def set_data(self, **kwargs):
        known_keys = {"start_date", "end_date", "PolarizationChannels", "area", "top", "skip"}

        if kwargs.get("start_date"):
            self.start_date = kwargs["start_date"]
            logger.debug("set start_date = %s", self.start_date)

        if kwargs.get("end_date"):
            self.end_date = kwargs["end_date"]
            logger.debug("set end_date = %s", self.end_date)

        if kwargs.get("PolarizationChannels"):
            value = kwargs["PolarizationChannels"]
            if value not in self.VALID_POLARIZATION_CHANNELS:
                raise ValueError(
                    f"PolarizationChannels must be one of {self.VALID_POLARIZATION_CHANNELS}, got {value!r}"
                )
            self.PolarizationChannels = value
            logger.debug("set PolarizationChannels = %s", self.PolarizationChannels)

        if kwargs.get("area"):
            self.area = kwargs["area"]
            logger.debug("set area = %s", self.area)

        if kwargs.get("top") is not None:
            self.top = int(kwargs["top"])
            logger.debug("set top = %d", self.top)

        if kwargs.get("skip") is not None:
            self.skip = int(kwargs["skip"])
            logger.debug("set skip = %d", self.skip)

        for key, value in kwargs.items():
            if key not in known_keys:
                logger.debug("Ignored unknown kwarg: %s = %r", key, value)

    def get_composite_url(self):
        filters = []

        if self.start_date:
            filters.append(f"ContentDate/Start gt {self.start_date}")

        if self.end_date:
            filters.append(f"ContentDate/Start lt {self.end_date}")

        if self.PolarizationChannels:
            filters.append(f"PolarisationChannels eq '{self.PolarizationChannels}'")

        if self.area:
            filters.append(f"OData.CSC.Intersects(area=geography'SRID=4326;{self.area}')")

        filter_str = " and ".join(filters)
        url = f"{self.BASE_URL}?$filter={filter_str}"

        if self.top is not None:
            url += f"&$top={self.top}"

        if self.skip is not None:
            url += f"&$skip={self.skip}"

        return url

    def get_metadata_bursts(self, **kwargs):
        self.set_data(**kwargs)
        url = self.get_composite_url()
        logger.debug("Fetching metadata from URL: %s", url)
        response = self.session.get(url)
        response.raise_for_status()
        data = response.json()
        logger.info("Retrieved %d burst(s)", len(data.get("value", [])))
        return data
