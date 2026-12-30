// Reconhece apenas as instalações de persianas do cadastro (inclui nomes legados).
// "Instalação de Persianas" é a denominação genérica de instalações manuais.
export function installationDrive(description: string, category?:string): 'manual' | 'motorizado' | undefined {
  const name=description.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toUpperCase().trim().replace(/\s+/g,' ')
  if(category?.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toUpperCase().includes('INSTALAC') && /^PERSIANAS? ROLO$/.test(name)) return 'manual'
  if (/^INSTALACAO (?:DE )?PERSIANAS?(?: ROLO)? MOTORIZADAS?$/.test(name)) return 'motorizado'
  if (/^INSTALACAO (?:DE )?PERSIANAS?(?: ROLO)?(?: MANUA(?:L|IS))?$/.test(name)) return 'manual'
  return undefined
}
export const installationLabel=(drive:'manual'|'motorizado')=>drive==='manual'?'Instalação de Persianas':'Instalação de Persianas Motorizadas'
