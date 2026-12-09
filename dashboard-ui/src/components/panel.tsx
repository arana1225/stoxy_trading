import { ReactNode } from "react";

type PanelProps = {
    title: string;
    subtitle?: string;
    children: ReactNode;
    action?: ReactNode;
};

export function Panel({ title, subtitle, children, action }: PanelProps) {
    return (
        <section className="panel">
            <div className="panel-header">
                <div>
                    <p className="eyebrow">Decision Intelligence</p>
                    <h2>{title}</h2>
                    {subtitle ? <p className="panel-subtitle">{subtitle}</p> : null}
                </div>
                {action ? <div>{action}</div> : null}
            </div>
            {children}
        </section>
    );
}