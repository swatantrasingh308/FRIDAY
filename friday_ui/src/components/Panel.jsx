import React from 'react';
export default function Panel({title,actions,children,className=''}) {
 return <section className={'panel '+className}>
  {title&&<header className="panel-heading"><h2><i aria-hidden="true"/>{title}</h2>{actions}</header>}
  {children}
 </section>;
}
