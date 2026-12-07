"""Local news status and bounded refresh. The news model is EAF-HAT; this script never trains or downloads anything."""
import argparse
import json
import time

from pattern_intelligence.news.sentiment import SentimentEngine
from pattern_intelligence.news.service import NewsService
from pattern_intelligence.news import social


def loaded_status(engine, wait_seconds=180):
    """Start the background load and wait for it, so the printed state is the real one."""
    engine.warm_up()
    deadline = time.monotonic() + wait_seconds
    while engine.state == 'loading' and time.monotonic() < deadline:
        time.sleep(0.5)
    return engine.status()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['status', 'refresh'])
    args = parser.parse_args()
    if args.action == 'refresh':
        service = NewsService()
        loaded_status(service.sentiment)
        result = service.brief()
        print(json.dumps({'refresh': result['refresh'], 'coverage': result['coverage'],
                          'sources': result['sources'], 'model': result['model'], 'limits': result['limits']}, indent=2))
    else:
        print(json.dumps({**loaded_status(SentimentEngine()), 'x_source': social.status()}, indent=2))
