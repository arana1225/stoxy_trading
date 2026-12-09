import numpy as np, pandas as pd
def accuracy(y_true, y_pred): 
    return float((y_true==y_pred).mean()) if len(y_true) else float("nan")
def balanced_accuracy(y_true, y_pred):
    if not len(y_true): return float("nan")
    pos = (y_true==1); neg=(y_true==0)
    tpr = (y_pred[pos]==1).mean() if pos.any() else 0.0
    tnr = (y_pred[neg]==0).mean() if neg.any() else 0.0
    return float((tpr+tnr)/2.0)
def rmse(y_true, y_pred):
    return float(np.sqrt(np.mean((y_true-y_pred)**2))) if len(y_true) else float("nan")
def mape(y_true, y_pred):
    if not len(y_true): return float("nan")
    denom = np.clip(np.abs(y_true), 1e-8, None)
    return float(np.mean(np.abs((y_pred-y_true)/denom)))
def calib_bins(y_true, p_up, bins: int=10):
    if not len(y_true): return {"ece": float("nan")}
    df = pd.DataFrame({"y":y_true, "p":p_up}); df["bin"]=pd.cut(df["p"], bins=bins, labels=False)
    out=[]
    for _,g in df.groupby("bin"):
        if len(g)==0: continue
        out.append(abs(g["y"].mean() - g["p"].mean()))
    return {"ece": float(np.mean(out)) if out else float("nan")}
