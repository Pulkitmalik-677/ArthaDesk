"""Point-in-time entity news evidence. Not a price forecast or fusion signal."""
from datetime import datetime
from pydantic import BaseModel, Field, HttpUrl, field_validator, model_validator


class NewsEvidence(BaseModel):
    model_config={"extra":"forbid"}
    entity_id:str=Field(min_length=1,max_length=80)
    source_url:HttpUrl
    published_at_utc:datetime
    first_seen_at_utc:datetime
    content_sha256:str=Field(pattern=r"^[a-f0-9]{64}$")
    entity_sentiment:float=Field(ge=-1,le=1,allow_inf_nan=False)
    model_version:str=Field(min_length=1,max_length=80)

    @field_validator("published_at_utc","first_seen_at_utc")
    @classmethod
    def require_timezone(cls,value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("News timestamps require explicit timezone offsets")
        return value

    def available_at(self):
        return max(self.published_at_utc,self.first_seen_at_utc)

    def usable_at(self,cutoff):
        if cutoff.tzinfo is None:raise ValueError("Evidence cutoff requires a timezone")
        return self.available_at()<=cutoff
