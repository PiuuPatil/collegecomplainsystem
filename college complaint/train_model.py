
import pandas as pd
import pickle
from pathlib import Path

from sklearn.model_selection import train_test_split
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.metrics import accuracy_score, classification_report


# Project folder
BASE_DIR = Path(__file__).resolve().parent

# Dataset path
DATASET_PATH = BASE_DIR / "college_campus_complaint_dataset_2000_updated(1).csv"

# Model output path
MODEL_PATH = BASE_DIR / "complaint_model.pkl"


# Load dataset
df = pd.read_csv(DATASET_PATH)

print("Dataset loaded successfully!")
print("Dataset shape:", df.shape)


# Check required columns
required_columns = ["Complaint", "Category"]

for column in required_columns:
    if column not in df.columns:
        raise ValueError(f"Required column '{column}' not found in dataset.")


# Remove missing values
df = df.dropna(subset=["Complaint", "Category"])

# Remove empty text and category values
df["Complaint"] = df["Complaint"].astype(str).str.strip()
df["Category"] = df["Category"].astype(str).str.strip()

df = df[
    (df["Complaint"] != "") &
    (df["Category"] != "")
]

# Input and target
X = df["Complaint"]
y = df["Category"]

print("\nTotal complaints:", len(df))
print("\nCategory distribution:")
print(y.value_counts())


# Split dataset into training and testing sets
X_train, X_test, y_train, y_test = train_test_split(
    X,
    y,
    test_size=0.2,
    random_state=42,
    stratify=y
)


# Create AI model
model = Pipeline([
    (
        "tfidf",
        TfidfVectorizer(
            lowercase=True,
            stop_words="english",
            ngram_range=(1, 2)
        )
    ),
    (
        "classifier",
        LogisticRegression(
            max_iter=1000,
            random_state=42
        )
    )
])


# Train model
print("\nTraining model...")
model.fit(X_train, y_train)


# Test model
y_pred = model.predict(X_test)

accuracy = accuracy_score(y_test, y_pred)

print("\nTraining completed successfully!")
print(f"Model accuracy: {accuracy * 100:.2f}%")

print("\nClassification Report:")
print(classification_report(y_test, y_pred, zero_division=0))


# Save complete pipeline
with open(MODEL_PATH, "wb") as file:
    pickle.dump(model, file)

print("\nModel saved successfully!")
print("Saved at:", MODEL_PATH)

