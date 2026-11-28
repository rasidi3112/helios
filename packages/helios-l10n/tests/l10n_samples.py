import json

from helios_l10n.pipeline import BriefClaim, BriefDoc, BriefPlace, BriefQuestion
from helios_models import ModelResponse, TokenUsage

PERIOD = "(January 2001 - December 2025, NASA POWER/MERRA-2)"
RAIN = f"Long-term mean annual precipitation at the representative point of Khon Kaen is about 1,366 mm {PERIOD}."
SEASON = ("At the representative point of Khon Kaen, the rainy season runs from May to October (6 months with more than "
          "100 mm each) and brings about 88% of the year's rain; August is the wettest month (about 264 mm) and "
          f"December the driest (about 4 mm) {PERIOD}.")
EDGES = ("Its start and end depend on the 100 mm threshold: with 120 mm the season would run May to September, and with "
         "80 mm April to October.")
COMPARE = ("The comparison depends on the 100 mm threshold: with 120 mm both run May to September; with 80 mm Khon Kaen's "
           "runs April to October (7 months) and Vientiane's runs May to October (6 months).")
WORK = ("“Farmer participatory varietal selection in Lao lowland rice systems” by Leigh K. Vial and others (2008) has "
        "been cited 2 times according to OpenAlex.")
WORK_FULL = ("“Future rice farming threatened by drought in the Lower Mekong Basin” by Hyunwoo Kang and others (2021), "
             "published in Scientific Reports, has been cited 103 times according to OpenAlex "
             "(doi:10.1038/s41598-021-88405-2).")


def doc(statements):
    claims = [BriefClaim(id=f"clm_{i}", rq_id="RQ1", statement=s, citation="verified") for i, s in enumerate(statements)]
    return BriefDoc(question="When is the rainy season in Khon Kaen?", inquiry_id="inq_1", run_id="run_l10n",
                    world="helios-demo", commit="abcdef012345", claims_uri="helios://worlds/helios-demo@abcdef012345/claims",
                    places=[BriefPlace(name="Khon Kaen", local_name="ขอนแก่น", country="THA", admin_area_id="iso3166-2:TH-40",
                                       query="Khon Kaen", match="exact")],
                    questions=[BriefQuestion(id="RQ1", kind="rainfall_seasonality", question="When?", status="answered",
                                             claims=[c.id for c in claims], places=["Khon Kaen"])],
                    claims=claims, verifier="helios-verifier/rules-v1")


class ScriptedTranslator:
    provider = "fake"

    def __init__(self, answer):
        self.answer = answer

    def complete(self, binding, request):
        text = json.dumps(self.answer) if not isinstance(self.answer, str) else self.answer
        return ModelResponse(text=text, model=binding.model, stop_reason="end_turn",
                             usage=TokenUsage(input_tokens=500, output_tokens=80), raw={"text": text})
