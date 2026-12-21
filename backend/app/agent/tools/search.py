from app.core.config import SAMPLES


def search(web_query, ref):
    return dict(SAMPLES["WebSource"], ref=ref)
