"use client";

type Props = {
    stock3m?: number | null;
    sector3m?: number | null;
    nifty3m?: number | null;
    sectorName?: string | null;
};

function fmtPct(v: number | null | undefined): { text: string; cls: string } {
    if (v == null) return { text: "—", cls: "" };
    const sign = v > 0 ? "+" : "";
    return {
        text: `${sign}${v.toFixed(2)}%`,
        cls: v > 0 ? "pct--up" : v < 0 ? "pct--down" : "",
    };
}

function fmtDelta(v: number | null | undefined): { text: string; cls: string } {
    if (v == null) return { text: "—", cls: "" };
    const sign = v > 0 ? "+" : "";
    return {
        text: `${sign}${v.toFixed(2)}pp`,
        cls: v > 0 ? "pct--up" : v < 0 ? "pct--down" : "",
    };
}

type Row = { label: string; value: { text: string; cls: string }; indent?: boolean };

export function SectorContextBlock({ stock3m, sector3m, nifty3m, sectorName }: Props) {
    const allNull = stock3m == null && sector3m == null && nifty3m == null;
    if (allNull) return null;

    const stockVsSector =
        stock3m != null && sector3m != null ? stock3m - sector3m : null;
    const sectorVsNifty =
        sector3m != null && nifty3m != null ? sector3m - nifty3m : null;

    const rows: Row[] = [
        {
            label: "Stock (3m)",
            value: fmtPct(stock3m),
        },
        {
            label: `${sectorName ?? "Sector"} index (3m)`,
            value: fmtPct(sector3m),
        },
        {
            label: "NIFTY 50 (3m)",
            value: fmtPct(nifty3m),
        },
        {
            label: "Stock vs sector",
            value: fmtDelta(stockVsSector),
            indent: true,
        },
        {
            label: "Sector vs NIFTY",
            value: fmtDelta(sectorVsNifty),
            indent: true,
        },
    ];

    return (
        <div className="sector-ctx-block" aria-label="Sector context comparison">
            <h4 className="exp-block__heading">Sector context</h4>
            <table className="sector-ctx-table">
                <tbody>
                    {rows.map((row) => (
                        <tr
                            key={row.label}
                            className={`sector-ctx-row${row.indent ? " sector-ctx-row--delta" : ""}`}
                        >
                            <td className="sector-ctx-label">{row.label}</td>
                            <td className={`sector-ctx-value tabular-nums ${row.value.cls}`}>
                                {row.value.text}
                            </td>
                        </tr>
                    ))}
                </tbody>
            </table>
            <p className="sector-ctx-disclaimer">
                3-month returns approximate (~63 trading days). Past performance is not indicative of future results.
            </p>
        </div>
    );
}
