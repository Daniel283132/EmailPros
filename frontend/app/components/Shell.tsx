'use client';
import Link from 'next/link';
import {usePathname} from 'next/navigation';
export default function Shell({children}:{children:React.ReactNode}){
 const path=usePathname();
 const items=[['/','Dashboard','⌂'],['/templates','Templates','✉'],['/campaigns','Campaign','➤'],['/recipients','Recipients','♙']];
 return <div className="app-shell"><aside className="sidebar"><Link className="brand" href="/"><span className="brand-mark">➤</span>EmailPro</Link><nav>{items.map(([href,label,ico])=><Link key={href} className={'nav-link '+(path===href?'active':'')} href={href}><span>{ico}</span>{label}</Link>)}</nav><div className="side-bottom">Email campaign workspace</div></aside><main className="main-area">{children}</main></div>
}
