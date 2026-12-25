# -*- coding: utf-8 -*-
"""Fingerprints shared by the IronPython model checks."""
import hashlib


def sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def object_fingerprint(objects):
    return dict((str(obj.Id), (int(obj.Geometry.DataCRC(0)), obj.Attributes.ToJSON(None))) for obj in objects)


def document_fingerprint(doc):
    import PlanSection
    digest = hashlib.sha256()
    objects = PlanSection.objects(doc)
    for definition in doc.InstanceDefinitions:
        if not definition.IsDeleted:
            objects.extend(definition.GetObjects())
    for obj in sorted(objects, key=lambda item: str(item.Id)):
        record = str(obj.Id) + ":" + str(obj.Geometry.DataCRC(0)) + ":" + obj.Attributes.ToJSON(None)
        digest.update(record.encode("utf-8"))
    for layer in doc.Layers:
        if not layer.IsDeleted:
            digest.update(layer.ToJSON(None).encode("utf-8"))
    return digest.hexdigest()
