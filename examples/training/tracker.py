"""Run after installing ./sdk. This example uses no network or ML dependencies."""
from xiaoxi import Tracker

with Tracker('点云分类', total=200, metric='val_acc', target=86, unit='%', scale=100,
             direction='max', path='classification.jsonl') as tracker:
    tracker.log(epoch=120, step=12000, phase='train', train_loss=.18524)
    tracker.log(epoch=120, step=12000, phase='val', val_acc=.851, checkpoint='model-120.pt')
    tracker.log(epoch=123, step=12300, phase='train', train_loss=.18537)

with Tracker('数据预处理', total=3, kind='data', path='preprocessing.jsonl') as tracker:
    for count in (50, 100, 150):
        tracker.log(items=count)
