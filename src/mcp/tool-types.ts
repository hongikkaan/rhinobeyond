type XYZ = [number, number, number];

type Bounds = { min: XYZ; max: XYZ };

type TextTest = { key: string; any_of: string[] };

type DictionaryTest = { source: "attributes" | "geometry"; key: string; any_of: Array<string | boolean | number> };

type PlacementDestination = { space: "ModelSpace"; layout_id?: never } | {
  space: "PageSpace";
  // PageSpace에서만 필수인 Layout MainViewport GUID. Detail ID는 사용하지 않는다.
  layout_id: string;
};
