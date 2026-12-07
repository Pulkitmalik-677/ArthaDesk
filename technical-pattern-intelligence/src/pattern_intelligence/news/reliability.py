"""Descriptive evidence checks. These are not confidence or return probabilities."""
from collections import defaultdict


def tone_label(score):
    return 'unavailable' if score is None else 'bullish' if score>.15 else 'bearish' if score<-.15 else 'neutral'


def evidence_checks(stories,scored,score,label):
    publishers=defaultdict(float)
    for article in scored:
        # Two feeds from one publisher are not two independent publishers.
        name=article.get('source_name','Unknown publisher').split(' · ')[0].strip()
        publishers[name]+=article['weight']
    sources=sorted(({'publisher':name,'weight':weight} for name,weight in publishers.items()),key=lambda s:-s['weight'])
    removals=[]
    for article in scored:
        denominator=1-article['weight']
        remaining=(score-article['contribution'])/denominator if denominator>1e-12 else None
        remaining=max(-1.,min(1.,remaining)) if remaining is not None else None
        alternative=tone_label(remaining)
        removals.append({'id':article['id'],'title':article['title'],'url':article['url'],
                         'score_without_story':remaining,'label_without_story':alternative,
                         'label_changed':alternative!=label,
                         'score_change':abs(remaining-score) if remaining is not None else None})
    opposite=any(a['stock_sentiment']['direction']=='bullish' for a in scored) and any(a['stock_sentiment']['direction']=='bearish' for a in scored)
    reading=('insufficient_evidence' if not scored else 'balanced_opposing_news' if label=='neutral' and opposite
             else 'neutral_language' if all(a['stock_sentiment']['direction']=='neutral' for a in scored) else 'directional_news_tone')
    warnings=[]
    if scored and len(scored)<3:warnings.append({'code':'small_sample','message':f'Only {len(scored)} classified {"story supports" if len(scored)==1 else "stories support"} this reading.'})
    if sources and sources[0]['weight']>=.75:
        warnings.append({'code':'publisher_concentration','message':f'{sources[0]["publisher"]} supplies {sources[0]["weight"]*100:.0f}% of scored weight. Coverage is concentrated in one publisher.'})
    changes=sum(r['label_changed'] for r in removals)
    if len(scored)>1 and changes:
        warnings.append({'code':'removal_sensitive','message':f'Removing one story changes the reading in {changes} of {len(scored)} checks. The headline label is sensitive to individual stories.'})
    if reading=='balanced_opposing_news':
        warnings.append({'code':'opposing_news','message':'The neutral total balances bullish and bearish stories; it does not mean every story is neutral.'})
    if scored and label in {'bullish','bearish'} and not any(a['stock_sentiment']['direction']==label for a in scored):
        warnings.append({'code':'class_score_balance','message':f'No story has an individually {label} label. The overall direction comes from the balance of positive and negative class scores.'})
    return {'method':'descriptive_source_concentration_and_leave_one_story_out_v1','reading':reading,
            'classified_share':len(scored)/len(stories) if stories else None,
            'publisher_count':len(sources),'publisher_weights':sources,
            'largest_story_weight':max((a['weight'] for a in scored),default=None),
            'effective_weight_count':1/sum(a['weight']**2 for a in scored) if scored else 0.,
            'opposing_classifications':opposite,
            'leave_one_out':{'tested_stories':len(removals),'label_changes':changes,'results':removals},
            'warnings':warnings,
            'note':'Story removal renormalizes the remaining news weights. It tests score stability, not causal price impact. Publisher count and effective weight count do not establish independent evidence or calibrated confidence.'}
