"""SmallCNN 3-class experiment; grouped split, Arosuka holdout."""
import argparse, hashlib, json, random, zipfile, io
from pathlib import Path
import numpy as np, pandas as pd, torch
from PIL import Image
from torch import nn
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.metrics import accuracy_score, f1_score, classification_report, confusion_matrix
CLASSES=['Rusak Ringan','Rusak Sedang','Rusak Berat']
def run(dataset,out):
    torch.manual_seed(42); np.random.seed(42); random.seed(42); torch.set_num_threads(2)
    device='cuda' if torch.cuda.is_available() else 'cpu'
    with zipfile.ZipFile(dataset) as z:
        manifest=next(n for n in z.namelist() if n.endswith('/labels.csv')); base=manifest.rsplit('/',1)[0]+'/'
        d=pd.read_csv(z.open(manifest)); d=d[d.label.isin(CLASSES)].reset_index(drop=True)
        raw=[z.read(base+p) for p in d.original_image_path]; d['hash']=[hashlib.sha256(x).hexdigest() for x in raw]
        X=torch.tensor(np.stack([np.asarray(Image.open(io.BytesIO(x)).convert('RGB').resize((64,64)),dtype=np.uint8) for x in raw])).permute(0,3,1,2).float()/255
    y=torch.tensor(d.label.map({k:i for i,k in enumerate(CLASSES)}).to_numpy(),dtype=torch.long)
    ext=np.flatnonzero(d.source.str.contains('AROSUKA',case=False,na=False).to_numpy())
    pool=np.flatnonzero(~d.source.str.contains('AROSUKA',case=False,na=False).to_numpy() & ~d['hash'].isin(d.iloc[ext]['hash']).to_numpy() & ~d.split_group.isin(d.iloc[ext].split_group).to_numpy())
    parent={g:g for g in d.split_group.unique()}
    def find(x):
        while x!=parent[x]: parent[x]=parent[parent[x]]; x=parent[x]
        return x
    for _,rows in d.groupby('hash'):
        g=rows.split_group.tolist()
        for x in g[1:]: parent[find(x)]=find(g[0])
    groups=np.array([find(g) for g in d.split_group]); pool=pool[~np.isin(groups[pool],groups[ext])]
    tv,te=next(StratifiedGroupKFold(n_splits=7,shuffle=True,random_state=42).split(pool,y[pool],groups[pool])); trainval=pool[tv];test=pool[te]
    tr,va=next(StratifiedGroupKFold(n_splits=6,shuffle=True,random_state=43).split(trainval,y[trainval],groups[trainval]));train=trainval[tr];val=trainval[va]
    for a,b in [(train,val),(train,test),(val,test),(train,ext),(val,ext),(test,ext)]:
        assert not set(groups[a])&set(groups[b]); assert not set(d.iloc[a]['hash'])&set(d.iloc[b]['hash'])
    model=nn.Sequential(nn.Conv2d(3,16,3,padding=1),nn.BatchNorm2d(16),nn.ReLU(),nn.MaxPool2d(2),nn.Conv2d(16,32,3,padding=1),nn.BatchNorm2d(32),nn.ReLU(),nn.MaxPool2d(2),nn.Conv2d(32,64,3,padding=1),nn.BatchNorm2d(64),nn.ReLU(),nn.MaxPool2d(2),nn.AdaptiveAvgPool2d((2,2)),nn.Flatten(),nn.Dropout(.3),nn.Linear(256,3)).to(device)
    counts=torch.bincount(y[train],minlength=3); loss=nn.CrossEntropyLoss(weight=(len(train)/(3*counts.float())).to(device)); opt=torch.optim.AdamW(model.parameters(),lr=.001,weight_decay=.001)
    loader=torch.utils.data.DataLoader(torch.utils.data.TensorDataset(X[train],y[train]),batch_size=32,shuffle=True,generator=torch.Generator().manual_seed(42))
    def pred(idx):
        model.eval()
        with torch.no_grad():return torch.cat([model(chunk.to(device)).argmax(1).cpu() for chunk in X[idx].split(64)]).numpy()
    best=-1; history=[]
    for epoch in range(1,13):
        model.train(); losses=[]
        for xx,yy in loader:
            if random.random()<.5: xx=xx.flip(-1)
            opt.zero_grad(); l=loss(model(xx.to(device)),yy.to(device));l.backward(); opt.step();losses.append(l.item())
        p=pred(val); vf=float(f1_score(y[val],p,average='macro',labels=[0,1,2],zero_division=0)); history.append({'epoch':epoch,'train_loss':float(np.mean(losses)),'val_macro_f1':vf})
        if vf>best: best=vf; state={k:v.cpu().clone() for k,v in model.state_dict().items()};best_epoch=epoch
        print(epoch,round(vf,4),flush=True)
    model.load_state_dict(state); majority=int(counts.argmax()); results={}
    for name,idx in [('internal_test',test),('external_arosuka',ext)]:
        p=pred(idx); yy=y[idx].numpy();results[name]={'n':len(idx),'accuracy':accuracy_score(yy,p),'macro_f1':f1_score(yy,p,labels=[0,1,2],average='macro',zero_division=0),'baseline_accuracy':float(np.mean(yy==majority)),'baseline_macro_f1':f1_score(yy,np.full(len(idx),majority),labels=[0,1,2],average='macro',zero_division=0),'confusion_matrix':confusion_matrix(yy,p,labels=[0,1,2]).tolist(),'per_class':classification_report(yy,p,labels=[0,1,2],target_names=CLASSES,output_dict=True,zero_division=0)}
    metrics={'model':'SmallCNN 3 convolution blocks, from scratch','classes':CLASSES,'seed':42,'image_size':64,'draft_labels':True,'best_epoch':best_epoch,'splits':{k:{'n':len(i),'groups':len(set(groups[i])),'class_counts':torch.bincount(y[i],minlength=3).tolist()} for k,i in [('train',train),('val',val),('test',test),('external',ext)]},'history':history,'results':results,'limitation':'Grouped by source record and exact file hash only; near-duplicates across records and label correctness not independently audited. Different task and split from historical CLIP 2-class results.'}
    out=Path(out);out.mkdir(parents=True,exist_ok=True);(out/'metrics_cnn.json').write_text(json.dumps(metrics,indent=2));torch.save({'state_dict':state,'classes':CLASSES,'size':64},out/'smallcnn.pt');print(json.dumps(metrics['results'],indent=2))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('dataset');p.add_argument('--out',default='cnn_results');a=p.parse_args();run(a.dataset,a.out)
