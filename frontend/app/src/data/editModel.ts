/** 在线编辑模型（后端 rdflib 提取/重建，与 Playground 子集模型解耦） */

/** rdfs:label 的一个语言变体（#434，只读补充）。 */
export interface EditModelLabel {
  value: string;
  lang: string | null;
  /** 显式 datatype IRI（如 xsd:string）；语言标签字面量没有。 */
  datatype?: string | null;
}

export interface EditModelClass {
  id: string;
  label: string;
  /** 全量语言变体；后端 edit-model 总是返回，保存时按语言对齐。 */
  labels?: EditModelLabel[] | null;
  parent: string | null;
  description: string;
}

export interface EditModelObjectProp {
  id: string;
  label: string;
  labels?: EditModelLabel[] | null;
  domain: string | null;
  range: string | null;
  /** FunctionalProperty / InverseFunctionalProperty / TransitiveProperty / SymmetricProperty / AsymmetricProperty / ReflexiveProperty / IrreflexiveProperty */
  characteristics: string[];
  /** 逆属性短名（#117）；null / undefined 表示不声明 */
  inverseOf?: string | null;
}

export interface EditModelDataProp {
  id: string;
  label: string;
  labels?: EditModelLabel[] | null;
  domain: string | null;
  /** 标量类型短名（xsd:string / integer / decimal / boolean / date / datetime…） */
  range: string | null;
}

export interface EditModelAssertion {
  prop: string;
  value: string;
  /** true = 对象属性（IRI 短名）；false = 数据属性（字面量） */
  isObject: boolean;
}

export interface EditModelIndividual {
  id: string;
  label: string;
  labels?: EditModelLabel[] | null;
  types: string[];
  assertions: EditModelAssertion[];
}

/** 模板定义类 X ≡ A ⊓ ∃p.C（#117 阶段 3）。 */
export interface EditModelDefinedClass {
  name: string;
  baseClass: string;
  property: string;
  valueClass: string;
}

/** 具名互斥公理 a owl:disjointWith b（#112）。按方向逐条保留，不做对称去重。 */
export interface EditModelDisjoint {
  a: string;
  b: string;
}

export interface EditModel {
  ontologyName: string;
  namespace: string;
  classes: EditModelClass[];
  objectProps: EditModelObjectProp[];
  dataProps: EditModelDataProp[];
  individuals: EditModelIndividual[];
  /** 可选：具名互斥公理；undefined 表示不修改底图，[] 表示显式清空 */
  disjoints?: EditModelDisjoint[];
  /** 可选：模板定义类；undefined 表示不修改底图，[] 表示显式清空模板定义 */
  definedClasses?: EditModelDefinedClass[];
}

export const PROPERTY_CHARACTERISTICS = [
  'FunctionalProperty',
  'InverseFunctionalProperty',
  'TransitiveProperty',
  'SymmetricProperty',
  'AsymmetricProperty',
  'ReflexiveProperty',
  'IrreflexiveProperty',
] as const;

export const XSD_DATATYPES = [
  'string', 'integer', 'decimal', 'double', 'float', 'boolean',
  'date', 'dateTime', 'time', 'duration', 'anyURI',
];

export function emptyEditModel(name = 'new-ontology', ns = 'http://example.org/new-ontology#'): EditModel {
  return {
    ontologyName: name,
    namespace: ns,
    classes: [],
    objectProps: [],
    dataProps: [],
    individuals: [],
    disjoints: [],
    definedClasses: [],
  };
}

/** 编辑模型 → 图谱预览数据：类节点 + subClassOf 边；个体节点 + 类型断言边 */
export function editModelToGraphData(m: EditModel) {
  const classIds = new Set(m.classes.map((c) => c.id));
  const nodes: { id: string; label: string; type: 'class' | 'individual' }[] = m.classes.map((c) => ({ id: c.id, label: c.label || c.id, type: 'class' }));
  const edges = m.classes
    .filter((c) => c.parent && c.parent !== c.id && classIds.has(c.parent))
    .map((c) => ({ id: `subclass--${c.id}--${c.parent}`, source: c.id, target: c.parent!, label: 'subClassOf', provenance: 'asserted' as const }));
  for (const i of m.individuals) {
    nodes.push({ id: i.id, label: i.label || i.id, type: 'individual' as const });
    for (const t of i.types) {
      if (classIds.has(t)) edges.push({ id: `type--${i.id}--${t}`, source: i.id, target: t, label: 'rdf:type', provenance: 'asserted' as const });
    }
  }
  return { nodes, edges };
}
