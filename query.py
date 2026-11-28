import chromadb
client=chromadb.Client()

collection =client.create_collection(name="vehicles")

print("collection created : ",collection.name)

#Add Data to the collection

collection.add(
    documents=[
        "cars run on land",
        "planes fly in the sky",
        "Boats travels in water",
        "Bus in public transport on road"
    ],
    ids=["car1","plane1","boat1","bus1"]
)

#Query th collection

results=collection.query(
    query_texts=["vehicles that run on road"],
    n_results=2
)

#print the output

print(results)