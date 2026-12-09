"use client";

type Props = {
    pe?: number | null;
    pb?: number | null;
    dividendYield?: number | null;
    sectorMedianPe?: number | null;
    sectorMedianPb?: number | null;
    sectorMedianDividendYield?: number | null;
};

function fmtVal(v: number | null | undefined): string {
    if (v == null) return "—";
    return v.toFixed(2);
}

function fmtYield(v: number | null | undefined): string {
    if (v == null) return "—";
    return `${v.toFixed(2)}%`;
}

function ValCard({
    label,
    stock,
    sector,
}: {
    label: string;
    stock: string;
    sector: string;
}) {
    return (
        <div className="val-card">
            <span className="val-card__label">{label}</span>
            <span className="val-card__stock tabular-nums">{stock}</span>
            {sector !== "—" && (
                <span className="val-card__sector-row">
                    <span className="val-card__sector-label">Sector median</span>
                    <span className="val-card__sector-val tabular-nums">{sector}</span>
                </span>
            )}
        </div>
    );
}

export function ValuationBlock({
    pe,
    pb,
    dividendYield,
    sectorMedianPe,
    sectorMedianPb,
    sectorMedianDividendYield,
}: Props) {
    const allNull = pe == null && pb == null && dividendYield == null;
    if (allNull) return null;

    return (
        <div className="val-block" aria-label="Valuation metrics">
            <h3 className="val-block__heading">Valuation</h3>
            <div className="val-block__grid">
                <ValCard label="P/E" stock={fmtVal(pe)} sector={fmtVal(sectorMedianPe)} />
                <ValCard label="P/B" stock={fmtVal(pb)} sector={fmtVal(sectorMedianPb)} />
                <ValCard
                    label="Div. yield"
                    stock={fmtYield(dividendYield)}
                    sector={fmtYield(sectorMedianDividendYield)}
                />
            </div>
            <p className="val-block__disclaimer">
                Fundamental data sourced from last filing. Not adjusted for real-time price changes.
            </p>
        </div>
    );
}
